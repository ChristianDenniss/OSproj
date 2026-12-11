"""Live dashboard state from webshell admin output (no strace / syscall modeling)."""

from __future__ import annotations

import os
import re
import stat
import threading
import time
from collections import deque

import explain

STATUS_UPTIME = re.compile(
    r"\[status\] uptime=.* active_clients=(\d+) requests_served=(\d+) bytes_sent=(\d+)"
)
STATUS_STATE = re.compile(
    r"\[status\] state=(\w+) io_jobs_in_use=(\d+)/(\d+) log_pending=(\d+) log_written=(\d+) "
    r"children=(\d+) send_would_block=(\d+)"
)
CACHE_STATS = re.compile(
    r"\[cache\] hits=(\d+) misses=(\d+) hit_ratio=(\S+) frames_used=(\d+)/(\d+) "
    r"\S+ evictions=(\d+) epoch=(\d+)"
)


class DashboardState:
    def __init__(self, config: dict):
        self.lock = threading.Lock()
        self.config = config
        self.server_pid: int | None = None
        self.phase = "starting"
        self.started = time.time()
        self.stats: dict = {}
        self.log = {
            "capacity": config.get("log_capacity", 256),
            "pending": 0,
            "written": 0,
            "flushes": 0,
        }
        self.console: deque = deque(maxlen=400)
        self.console_seq = 0
        self.activity: deque = deque(maxlen=800)
        self.activity_seq = 0
        self._log_offset = 0
        self.version = 0

    def set_server_pid(self, pid: int):
        with self.lock:
            self.server_pid = pid

    def activity_line(self, kind: str, text: str, detail: str | None = None):
        self.activity_seq += 1
        self.activity.append(
            {
                "seq": self.activity_seq,
                "ts": time.time(),
                "kind": kind,
                "text": text,
                "detail": detail,
            }
        )

    def drain_access_log(self):
        path = self.config.get("log_path")
        if not path or not os.path.isfile(path):
            return
        try:
            with open(path, "rb") as f:
                f.seek(self._log_offset)
                chunk = f.read()
        except OSError:
            return
        if not chunk:
            return
        self._log_offset += len(chunk)
        for raw in chunk.decode("utf-8", "replace").splitlines():
            line = raw.strip()
            if line:
                self.activity_line("access", line)

    def activity_since(self, after: int = 0):
        with self.lock:
            self.drain_access_log()
            lines = [ln for ln in self.activity if ln["seq"] > after][-400:]
            return {"lines": lines, "last_seq": self.activity_seq}

    def console_line(self, text: str, source: str = "server"):
        self.console_seq += 1
        self.console.append({"seq": self.console_seq, "text": text, "source": source})
        kind = "admin" if source == "ui" else "server"
        self.activity_line(kind, text)

    def handle_stdout(self, line: str, *, echo: bool = True):
        with self.lock:
            self.version += 1
            if "[webshell] listening" in line:
                self.phase = "running"
            m = STATUS_UPTIME.search(line)
            if m:
                self.stats["active_clients"] = int(m.group(1))
                self.stats["requests_served"] = int(m.group(2))
                self.stats["bytes_sent"] = int(m.group(3))
            m = STATUS_STATE.search(line)
            if m:
                self.stats["state"] = m.group(1)
                self.stats["jobs_in_use"] = int(m.group(2))
                self.stats["job_limit"] = int(m.group(3))
                self.log["pending"] = int(m.group(4))
                self.log["written"] = int(m.group(5))
                self.stats["children"] = int(m.group(6))
                self.stats["send_would_block"] = int(m.group(7))
            m = CACHE_STATS.search(line)
            if m:
                self.stats["cache_hits"] = int(m.group(1))
                self.stats["cache_misses"] = int(m.group(2))
                self.stats["hit_ratio"] = m.group(3)
                self.stats["frames_used"] = int(m.group(4))
                self.stats["cache_capacity"] = int(m.group(5))
                self.stats["cache_evictions"] = int(m.group(6))
                self.stats["epoch"] = int(m.group(7))
            if line.startswith("[cache] flushed"):
                self.stats["last_cache_flush"] = time.time()
            if line.startswith("[shutdown]") and "stopped accepting" in line:
                self.phase = "draining"
            if line.startswith("[webshell] Stopped."):
                self.phase = "stopped"
                for key, val in re.findall(r"(\w+)=(\d+)", line):
                    self.stats["final_" + key] = int(val)
            if echo:
                self.console_line(line)

    def snapshot(self, console_after: int = 0, since: int = 0):
        with self.lock:
            new_console = [ln for ln in self.console if ln["seq"] > console_after][-200:]
            if since and self.version == since and not new_console:
                return {"unchanged": True, "version": self.version}
            return {
                "version": self.version,
                "phase": self.phase,
                "pid": self.server_pid,
                "uptime": time.time() - self.started,
                "config": {k: v for k, v in self.config.items() if k != "poll_text"},
                "stats": dict(self.stats),
                "log": dict(self.log),
                "console": new_console,
            }

    def server_ids(self):
        pid = self.server_pid
        if pid:
            try:
                with open(f"/proc/{pid}/status") as f:
                    for row in f:
                        if row.startswith("Uid:"):
                            uid = int(row.split()[1])
                            break
                    else:
                        uid = os.getuid()
                gids = set(os.getgroups()) | {os.getgid()}
                return uid, gids
            except OSError:
                pass
        return os.getuid(), set(os.getgroups()) | {os.getgid()}

    def doc_root_listing(self):
        root = self.config["root_abs"]
        uid, gids = self.server_ids()
        items = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            rel_dir = os.path.relpath(dirpath, root)
            names = sorted(filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))])
            for name in names:
                rel = name if rel_dir == "." else f"{rel_dir}/{name}"
                full = os.path.join(root, rel)
                try:
                    lst = os.lstat(full)
                except OSError:
                    continue
                code, why = explain.file_verdict(root, rel, uid, gids)
                items.append(
                    {
                        "path": "/" + rel,
                        "mode": stat.filemode(lst.st_mode),
                        "size": lst.st_size,
                        "owner": explain.user_name(lst.st_uid),
                        "status": code,
                        "why": why,
                    }
                )
                if len(items) >= 200:
                    return items
        return items

    def inspect(self, kind: str | None, key: str | None):
        """Static reference text for the demo UI (not live syscall reconstruction)."""
        if kind == "process":
            return {
                "title": "webshell process",
                "sections": [
                    {
                        "title": "Role",
                        "text": "One POSIX process (one PID), two threads sharing address space. Main thread: poll loop and HTTP. Worker: openat/pread and log batches, mutex-protected job rings.",
                    },
                    {
                        "title": "This run",
                        "rows": [
                            ["pid", str(self.server_pid or "?"), ""],
                            ["phase", self.phase, ""],
                            ["document root", self.config.get("root_abs", "?"), ""],
                        ],
                    },
                ],
            }
        if kind == "state" and key:
            return {
                "title": key,
                "sections": [{"title": "Connection state", "text": explain.STATE_WHY.get(key, "")}],
            }
        if kind == "cache":
            cap = self.stats.get("cache_capacity") or self.config.get("cache_frames", 64)
            return {
                "title": "Page cache",
                "sections": [
                    {
                        "title": "From admin cache stats",
                        "rows": [
                            ["capacity", f"{cap} frames × 4096 B", "LRU; keys are dev/ino/size/mtime."],
                            ["hits", str(self.stats.get("cache_hits", "?")), ""],
                            ["misses", str(self.stats.get("cache_misses", "?")), ""],
                            ["hit_ratio", str(self.stats.get("hit_ratio", "n/a")), ""],
                            ["evictions", str(self.stats.get("cache_evictions", "?")), ""],
                            ["epoch", str(self.stats.get("epoch", "?")), "Increments on cache flush."],
                        ],
                    }
                ],
            }
        if kind == "log":
            return {
                "title": "Access log",
                "sections": [
                    {
                        "title": "Ring buffer",
                        "rows": [
                            ["capacity", str(self.log["capacity"]), "Fixed slots; no malloc per request."],
                            ["pending", str(self.log["pending"]), "From `status`."],
                            ["written", str(self.log["written"]), "Records appended by the worker."],
                        ],
                    }
                ],
            }
        return {
            "title": "Reference",
            "sections": [{"title": "Live view", "text": "Metrics come from admin status and cache stats, polled every second."}],
        }