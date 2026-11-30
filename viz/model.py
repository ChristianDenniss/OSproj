"""Reconstructs the server's live state from its system calls and admin console output."""

import os
import re
import stat
import threading
import time
from collections import deque

import explain
from tracer import Exit, Signal, Syscall, decode_string, parse_fd, tcp_peer

PAGE = 4096
REQUEST_LINE_RE = re.compile(r"^([!#$%&'*+\-.^_`|~0-9A-Za-z]+) (\S+) (HTTP/\d\.\d)$")
STATUS_LINE_RE = re.compile(r"^HTTP/1\.\d (\d{3})")
PIPE_PAIR_RE = re.compile(r"\[(\d+)(?:<[^>]*>)?, (\d+)(?:<[^>]*>)?\]")
POLL_ENTRY_RE = re.compile(r"\{fd=(\d+)(?:<.*?>)?, (?:events|revents)=([A-Z|]+|0)\}")
STAT_RE = re.compile(r"st_mode=([A-Z_]+\|\d+|[A-Z_]+), st_size=(\d+)")


def now():
    return time.time()


class Model:
    def __init__(self, config):
        self.lock = threading.Lock()
        self.config = config
        self.main_pid = None
        self.worker_tid = None
        self.phase = "starting"
        self.started = now()
        self.setup = []
        self.signals = {}
        self.worker_block_mask = None
        self.pipes_seen = 0
        self.fds = {}
        self.children = {}
        self.descendants = set()
        self.conns = {}
        self.conn_by_fd = {}
        self.closed_conns = deque(maxlen=16)
        self.next_conn_id = 1
        self.file_owner = {}
        self.worker = {"state": "idle", "detail": "waiting on its condition variable", "since": now(),
                       "jobs": {"open": 0, "read": 0, "log": 0}, "history": deque(maxlen=24)}
        self.chain = None
        self.loop = {"polls": 0, "interest": [], "ready": [], "timeout": None, "interrupted": 0}
        capacity = config["cache_frames"]
        self.cache = {"capacity": capacity, "frames": [None] * capacity, "index": {}, "tick": 0,
                      "hits": 0, "misses": 0, "evictions": 0, "flashes": deque(maxlen=128), "flash_seq": 0}
        self.log = {"capacity": config["log_capacity"], "pending": 0, "written": 0, "flushes": 0,
                    "last_bytes": 0, "last_ts": None}
        self.stats = {}
        self.feed = deque(maxlen=500)
        self.feed_seq = 0
        self.console = deque(maxlen=300)
        self.console_seq = 0
        self.flows = deque(maxlen=3000)
        self.flow_seq = 0
        self.flow_published = 0
        self.flow_last = {}
        self.version = 0

    # ------------------------------------------------------------------ feed

    def emit(self, actor, text, ref=None, kind="info", ts=None):
        self.feed_seq += 1
        self.feed.append({"seq": self.feed_seq, "ts": ts or now(), "actor": actor, "kind": kind,
                          "text": text, "ref": ref})

    def flow(self, src, dst, label, kind="info", cid=None, group=None, size=0, ts=None, ref=None):
        """One arrow on the diagram. Bursts of the same group on the same edge merge into one arrow
        with a count, as long as the browser has not fetched it yet."""
        ts = ts or now()
        key = (src, dst, cid, group) if group else None
        if key is not None:
            last = self.flow_last.get(key)
            if last is not None and last["seq"] > self.flow_published and ts - last["ts"] < 0.4:
                last["count"] += 1
                last["size"] += size
                last["label"] = label
                return
        self.flow_seq += 1
        entry = {"seq": self.flow_seq, "ts": ts, "src": src, "dst": dst, "label": label, "kind": kind,
                 "cid": cid, "group": group, "count": 1, "size": size, "ref": ref}
        self.flows.append(entry)
        if key is not None:
            self.flow_last[key] = entry
            if len(self.flow_last) > 500:
                self.flow_last.clear()

    def console_line(self, text, source="server"):
        self.console_seq += 1
        self.console.append({"seq": self.console_seq, "text": text, "source": source})

    def flash(self, frame, kind):
        self.cache["flash_seq"] += 1
        self.cache["flashes"].append({"seq": self.cache["flash_seq"], "frame": frame, "kind": kind})

    # ------------------------------------------------------------- dispatch

    def handle(self, record):
        with self.lock:
            self.version += 1
            if isinstance(record, Exit):
                self.on_exit(record)
            elif isinstance(record, Signal):
                self.on_signal(record)
            elif isinstance(record, Syscall):
                if self.main_pid is None:
                    self.main_pid = record.tid
                tid = record.tid
                if tid in self.children:
                    self.on_child_call(self.children[tid], record)
                elif tid in self.descendants:
                    if record.name in ("clone", "clone3") and record.ret and record.ret > 0:
                        self.descendants.add(record.ret)
                elif tid == self.main_pid:
                    self.on_main_call(record)
                elif tid == self.worker_tid:
                    self.on_worker_call(record)

    # ------------------------------------------------------------ main thread

    def on_main_call(self, c):
        handler = getattr(self, "main_" + c.name, None)
        if handler is not None:
            handler(c)

    def note_setup(self, c, why=""):
        if self.phase == "starting":
            self.setup.append({"call": c.text(200), "why": why})

    def track_fd(self, fd, kind, label, c, **extra):
        entry = {"fd": fd, "kind": kind, "label": label, "opened": c.ts, "flags": [], "history": [c.text(200)]}
        entry.update(extra)
        self.fds[fd] = entry
        return entry

    def fd_history(self, fd, c, flag=None):
        entry = self.fds.get(fd)
        if entry is None:
            return
        entry["history"].append(c.text(200))
        if flag and flag not in entry["flags"]:
            entry["flags"].append(flag)

    def main_execve(self, c):
        self.note_setup(c, "The visualizer started the real webshell binary under strace.")

    def main_rt_sigaction(self, c):
        if not c.args:
            return
        name = c.args[0]
        if name not in explain.SIGNAL_WHY or len(c.args) < 2 or c.args[1] == "NULL":
            return
        handler = re.search(r"sa_handler=([^,]+)", c.args[1])
        flags = re.search(r"sa_flags=([^,}]+)", c.args[1])
        disposition = handler.group(1) if handler else "?"
        if disposition not in ("SIG_IGN", "SIG_DFL"):
            disposition = "handler (on_signal)"
        self.signals[name] = {"disposition": disposition, "flags": flags.group(1) if flags else "",
                              "why": explain.SIGNAL_WHY[name]}
        self.note_setup(c, explain.SIGNAL_WHY[name])

    def main_pipe2(self, c):
        m = PIPE_PAIR_RE.search(c.args[0]) if c.args else None
        if not m or c.ret != 0:
            return
        r, w = int(m.group(1)), int(m.group(2))
        self.pipes_seen += 1
        if self.pipes_seen == 1:
            self.track_fd(r, "signal-pipe", "signal self-pipe (read end)", c)
            self.track_fd(w, "signal-pipe", "signal self-pipe (write end)", c)
            self.note_setup(c, "Signal self-pipe: the handler writes one byte here; the loop polls the read end, so signals become ordinary events.")
        else:
            self.track_fd(r, "notify-pipe", "worker notify pipe (read end)", c)
            self.track_fd(w, "notify-pipe", "worker notify pipe (write end)", c)
            self.note_setup(c, "Notify pipe: the I/O worker writes a byte after each finished job; the event loop polls the read end.")

    def main_fcntl(self, c):
        fd, _ = c.fd(0)
        if fd is None or len(c.args) < 3:
            return
        if c.args[1] == "F_SETFL" and "O_NONBLOCK" in c.args[2]:
            self.fd_history(fd, c, "O_NONBLOCK")
        elif c.args[1] == "F_SETFD" and "FD_CLOEXEC" in c.args[2]:
            self.fd_history(fd, c, "FD_CLOEXEC")
        conn = self.conn_for_fd(fd)
        if conn is not None:
            conn["setup"].append(c.text(200))

    def main_openat(self, c):
        if c.ret is None or c.ret < 0 or len(c.args) < 3:
            return
        path, _ = decode_string(c.args[1])
        flags = c.args[2]
        if "O_DIRECTORY" in flags and self.phase == "starting":
            entry = self.track_fd(c.ret, "root", "document root " + (c.ret_deco or path), c, path=c.ret_deco)
            entry["flags"] = [f for f in flags.split("|")]
            self.note_setup(c, "The document root is opened once; every request path is resolved relative to this descriptor, never from the global filesystem root.")
        elif "O_APPEND" in flags:
            entry = self.track_fd(c.ret, "log", "access log " + (c.ret_deco or path), c, path=c.ret_deco)
            entry["flags"] = flags.split("|") + ([c.args[3]] if len(c.args) > 3 else [])
            self.note_setup(c, "The access log is opened write-only, append, close-on-exec, mode 0644.")
        elif path == "/dev/null":
            self.track_fd(c.ret, "devnull", "/dev/null for the next exec child's stdin", c)

    def main_socket(self, c):
        if c.ret is not None and c.ret >= 0:
            self.track_fd(c.ret, "listener", "listening socket", c)
            self.note_setup(c, "The TCP listening socket.")

    def main_setsockopt(self, c):
        fd, _ = c.fd(0)
        if fd is None or len(c.args) < 3:
            return
        option = c.args[2]
        self.fd_history(fd, c, option)
        conn = self.conn_for_fd(fd)
        if conn is not None:
            conn["setup"].append(c.text(200))
            if option not in conn["flags"]:
                conn["flags"].append(option)
        elif option == "SO_REUSEADDR":
            self.note_setup(c, explain.FLAG_WHY["SO_REUSEADDR"])

    def main_bind(self, c):
        self.note_setup(c, "Bind the listener to the configured port on all interfaces.")
        fd, _ = c.fd(0)
        self.fd_history(fd, c)

    def main_listen(self, c):
        self.note_setup(c, "Start accepting connections with a backlog of 128.")
        fd, _ = c.fd(0)
        self.fd_history(fd, c)

    def main_rt_sigprocmask(self, c):
        if self.worker_tid is None and len(c.args) >= 2 and c.args[0] == "SIG_BLOCK" and not c.args[1].startswith("~"):
            self.worker_block_mask = c.args[1].strip("[]").split()
            self.note_setup(c, "Block INT/TERM/CHLD/HUP/QUIT just before creating the worker, so the new thread inherits the mask and every signal is delivered to the event-loop thread.")

    def main_clone3(self, c):
        if c.args and "CLONE_THREAD" in c.args[0] and c.ret and c.ret > 0:
            self.worker_tid = c.ret
            self.note_setup(c, "pthread_create: the I/O worker thread. It shares memory and descriptors with the main thread (CLONE_VM, CLONE_FILES).")
            self.emit("main", f"started I/O worker thread (tid {c.ret})", ref={"type": "worker"}, ts=c.ts)

    def main_clone(self, c):
        if c.ret is None or c.ret <= 0:
            return
        flags = c.args[1] if len(c.args) > 1 else ""
        if "CLONE_THREAD" in flags:
            self.worker_tid = c.ret
            return
        child = {"pid": c.ret, "command": None, "state": "forked", "started": c.ts, "exited": None,
                 "status": None, "reaped": None, "setup": [{"by": "parent", "call": c.text(200),
                 "why": "fork(): a copy of the server process. Between fork and exec only async-signal-safe calls are allowed, because the worker thread may have held a lock at the moment of the fork."}]}
        self.children[c.ret] = child
        self.emit("main", f"fork() for exec: child pid {c.ret}", ref={"type": "child", "pid": c.ret}, ts=c.ts)
        self.flow("main", "children", f"fork() pid {c.ret}", ts=c.ts, ref={"type": "child", "id": c.ret})

    def main_setpgid(self, c):
        if len(c.args) >= 1:
            try:
                pid = int(c.args[0])
            except ValueError:
                return
            child = self.children.get(pid)
            if child is not None:
                child["setup"].append({"by": "parent", "call": c.text(200),
                                       "why": "The parent also sets the child's process group, so it is in place whichever side runs first."})

    def main_wait4(self, c):
        if c.ret is None or c.ret <= 0:
            return
        child = self.children.get(c.ret)
        status = c.args[1] if len(c.args) > 1 else ""
        if child is not None:
            child["reaped"] = c.ts
            child["state"] = "reaped"
            child["wait_status"] = status.strip("[]{}")
            self.emit("main", f"waitpid reaped pid {c.ret} ({child['wait_status']}): no zombie left",
                      ref={"type": "child", "pid": c.ret}, ts=c.ts)
            self.flow("main", "children", f"waitpid() reaps {c.ret}", kind="ok", ts=c.ts,
                      ref={"type": "child", "id": c.ret})

    def main_kill(self, c):
        if len(c.args) < 2:
            return
        try:
            target = int(c.args[0])
        except ValueError:
            return
        child = self.children.get(abs(target))
        if child is not None:
            scope = "its whole process group" if target < 0 else "the process"
            child["setup"].append({"by": "parent", "call": c.text(200),
                                   "why": f"Shutdown: send {c.args[1]} to {scope}, then SIGKILL after 2 s if it is still running."})
            self.emit("main", f"{c.args[1]} sent to {scope} of pid {abs(target)}", ref={"type": "child", "pid": abs(target)}, ts=c.ts)
            self.flow("main", "children", f"kill({c.args[0]}, {c.args[1]})", kind="warn", ts=c.ts,
                      ref={"type": "child", "id": abs(target)})

    def main_exit_group(self, c):
        self.phase = "stopped"
        self.emit("main", "process exited", kind="phase", ts=c.ts)

    def main_poll(self, c):
        self.loop["polls"] += 1
        if self.phase == "starting":
            self.phase = "running"
            self.emit("main", "event loop running: first poll()", kind="phase", ts=c.ts)
        interest = [(int(fd), ev) for fd, ev in POLL_ENTRY_RE.findall(c.args[0])] if c.args else []
        ready = [(int(fd), ev) for fd, ev in POLL_ENTRY_RE.findall(c.extra or "")]
        self.loop["interest"] = interest
        self.loop["ready"] = ready
        self.loop["timeout"] = c.args[2] if len(c.args) > 2 else None
        if c.err and c.err.startswith("ERESTART") or c.err == "EINTR":
            self.loop["interrupted"] += 1
        for fd, events in interest:
            conn = self.conn_for_fd(fd)
            if conn is None:
                continue
            conn["poll_events"] = events
            self.state_from_poll(conn, events)

    def state_from_poll(self, conn, events):
        if events == "POLLIN":
            conn["log_wait"] = False
            txn = conn["active"]
            if txn is not None and txn["status"] is not None and txn["finished"] is None:
                # POLLIN interest means the server has nothing in flight for this socket.
                self.finish_txn(conn, txn, time.time())
            if conn["active"] is None:
                conn["state"] = "READING_REQ"
        elif events == "POLLOUT":
            if conn["state"] not in ("SENDING_HEADERS", "SENDING_BODY"):
                conn["state"] = "SENDING_BODY" if conn["active"] and conn["active"]["header_done"] else "SENDING_HEADERS"
        elif events == "0" and conn["active"] is None and conn["queue"] == []:
            conn["state"] = "READING_REQ"
            conn["log_wait"] = True

    def main_accept(self, c):
        if c.ret is None or c.ret < 0:
            return
        peer = tcp_peer(c.ret_deco) or "?"
        cid = self.next_conn_id
        self.next_conn_id += 1
        conn = {"id": cid, "fd": c.ret, "peer": peer, "state": "READING_REQ", "poll_events": "POLLIN",
                "opened": c.ts, "closed": None, "bytes_in": 0, "bytes_out": 0, "txns": [], "queue": [],
                "active": None, "rx": "", "would_block": 0, "partial": 0, "close_reason": None,
                "flags": [], "setup": [c.text(200)], "log_wait": False, "peer_closed": False}
        self.conns[cid] = conn
        self.conn_by_fd[c.ret] = cid
        self.track_fd(c.ret, "client", f"client socket #{cid} ({peer})", c, conn=cid)
        self.emit("main", f"#{cid} accepted from {peer} on fd {c.ret}", ref={"type": "conn", "id": cid}, ts=c.ts)
        ref = {"type": "conn", "id": cid}
        self.flow("client", "listener", "connect", cid=cid, ts=c.ts, ref=ref)
        self.flow("listener", "main", f"accept() = fd {c.ret}", cid=cid, ts=c.ts, ref=ref)

    main_accept4 = main_accept

    def conn_for_fd(self, fd):
        cid = self.conn_by_fd.get(fd)
        return self.conns.get(cid) if cid is not None else None

    def main_recvfrom(self, c):
        fd, _ = c.fd(0)
        conn = self.conn_for_fd(fd)
        if conn is None or c.ret is None:
            return
        if c.ret == 0:
            conn["peer_closed"] = True
            return
        if c.ret < 0:
            return
        conn["bytes_in"] += c.ret
        data, truncated = decode_string(c.args[1]) if len(c.args) > 1 else ("", True)
        conn["rx"] += data
        self.extract_requests(conn, c.ts, truncated)

    main_recv = main_recvfrom

    def extract_requests(self, conn, ts, truncated):
        while True:
            end = conn["rx"].find("\r\n\r\n")
            if end < 0:
                if truncated or len(conn["rx"]) > 9000:
                    head = conn["rx"]
                    conn["rx"] = ""
                    if head.strip():
                        self.new_request(conn, head, ts, partial=True)
                return
            head = conn["rx"][:end]
            conn["rx"] = conn["rx"][end + 4:]
            self.new_request(conn, head, ts)

    def new_request(self, conn, head, ts, partial=False):
        head = head.lstrip("\r\n")
        first = head.split("\r\n", 1)[0]
        m = REQUEST_LINE_RE.match(first)
        method, target, version = (m.group(1), m.group(2), m.group(3)) if m else ("?", first[:80] or "?", "?")
        headers = {}
        for line in head.split("\r\n")[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        code, decoded = explain.decode_target(target) if m else (400, "unparsable request line")
        txn = {"n": len(conn["txns"]) + 1, "method": method, "target": target, "version": version,
               "headers": headers, "request_line": first[:200], "partial_trace": partial,
               "decode_status": code, "decoded": decoded if code == 0 else None, "decode_why": decoded if code else None,
               "status": None, "header_len": None, "header_sent": 0, "header_done": False,
               "content_length": 0, "body_sent": 0, "keep_alive": None, "started": ts, "finished": None,
               "open_chain": None, "file_path": None, "file_mode": None, "file_size": None,
               "read_pages": [], "accounted": 0, "hits": 0, "misses": 0, "partial": 0, "eagain": 0, "why": None}
        conn["txns"].append(txn)
        if len(conn["txns"]) > 50:
            conn["txns"].pop(0)
        conn["queue"].append(txn)
        conn["log_wait"] = False
        self.emit("main", f"#{conn['id']} request {method} {target}", ref={"type": "conn", "id": conn["id"]}, ts=ts)
        self.flow("client", "main", f"recv: {method} {target}"[:60], cid=conn["id"], ts=ts,
                  ref={"type": "conn", "id": conn["id"]})
        if conn["active"] is None:
            self.activate_next(conn, ts)

    def activate_next(self, conn, ts=None):
        if not conn["queue"]:
            return None
        txn = conn["queue"].pop(0)
        conn["active"] = txn
        if txn["method"] in ("GET", "HEAD") and txn["decode_status"] == 0:
            conn["state"] = "WAIT_FILE"
            self.flow("main", "worker", f"job: open {txn['decoded']}"[:60], cid=conn["id"], ts=ts,
                      ref={"type": "conn", "id": conn["id"]})
        else:
            conn["state"] = "SENDING_HEADERS"
        return txn

    def main_sendto(self, c):
        fd, _ = c.fd(0)
        conn = self.conn_for_fd(fd)
        if conn is None:
            return
        requested = int(c.args[2]) if len(c.args) > 2 and c.args[2].isdigit() else 0
        txn = conn["active"] or self.activate_next(conn)
        if txn is None:
            txn = self.unknown_txn(conn, c.ts)
        if not txn["header_done"] and txn["header_len"] is None:
            data, _ = decode_string(c.args[1]) if len(c.args) > 1 else ("", False)
            self.begin_response(conn, txn, data, requested, c.ts)

        ref = {"type": "conn", "id": conn["id"]}
        if c.ret is None or c.ret < 0:
            if c.err in ("EAGAIN", "EWOULDBLOCK"):
                conn["would_block"] += 1
                txn["eagain"] += 1
                self.emit("main", f"#{conn['id']} send() would block (EAGAIN): kernel send buffer full, now waiting for POLLOUT",
                          ref=ref, kind="warn", ts=c.ts)
                self.flow("main", "client", "EAGAIN: send buffer full", kind="warn", cid=conn["id"], group="eagain",
                          ts=c.ts, ref=ref)
            return

        conn["bytes_out"] += c.ret
        if c.ret < requested:
            conn["partial"] += 1
            txn["partial"] += 1
            if txn["partial"] <= 3:
                self.emit("main", f"#{conn['id']} partial write: kernel took {c.ret} of {requested} bytes; the rest stays staged",
                          ref=ref, kind="warn", ts=c.ts)

        if not txn["header_done"]:
            status = txn["status"]
            self.flow("main", "client", f"send: {status} headers", kind="ok" if status and status < 400 else "bad",
                      cid=conn["id"], ts=c.ts, ref=ref)
            txn["header_sent"] += c.ret
            if txn["header_sent"] >= (txn["header_len"] or 0):
                txn["header_done"] = True
                if self.body_expected(txn):
                    conn["state"] = "WAIT_PAGE" if txn["status"] == 200 else "SENDING_BODY"
                else:
                    self.finish_txn(conn, txn, c.ts)
            else:
                conn["state"] = "SENDING_HEADERS"
            return

        txn["body_sent"] += c.ret
        self.flow("main", "client", "send: body", cid=conn["id"], group="body", size=c.ret, ts=c.ts, ref=ref)
        self.account_pages(txn, conn["id"], c.ts)
        if txn["body_sent"] >= txn["content_length"]:
            self.finish_txn(conn, txn, c.ts)
        elif txn["body_sent"] % PAGE == 0 and txn["status"] == 200:
            conn["state"] = "WAIT_PAGE"
        else:
            conn["state"] = "SENDING_BODY"

    main_send = main_sendto

    def unknown_txn(self, conn, ts):
        self.new_request(conn, "? (request not captured by the trace) HTTP/?", ts, partial=True)
        return conn["active"] or self.activate_next(conn)

    def begin_response(self, conn, txn, data, requested, ts):
        txn["header_len"] = requested
        m = STATUS_LINE_RE.match(data)
        txn["status"] = int(m.group(1)) if m else None
        cl = re.search(r"\r\nContent-Length: (\d+)", data)
        txn["content_length"] = int(cl.group(1)) if cl else 0
        cn = re.search(r"\r\nConnection: ([\w-]+)", data)
        txn["keep_alive"] = (cn.group(1).lower() == "keep-alive") if cn else None
        conn["state"] = "SENDING_HEADERS"
        txn["why"] = explain.explain_status(txn)
        kind = "ok" if txn["status"] and txn["status"] < 400 else "bad"
        self.emit("main", f"#{conn['id']} response {txn['status']} for {txn['method']} {txn['target']} "
                          f"({txn['content_length']} B body{'' if self.body_expected(txn) else ', not sent'})",
                  ref={"type": "conn", "id": conn["id"]}, kind=kind, ts=ts)

    @staticmethod
    def body_expected(txn):
        return txn["method"] != "HEAD" and txn["content_length"] > 0

    def account_pages(self, txn, cid=None, ts=None):
        if txn["status"] != 200 or not txn["file_path"]:
            return
        last_page = (txn["body_sent"] - 1) // PAGE
        while txn["accounted"] <= last_page:
            page = txn["accounted"]
            txn["accounted"] += 1
            if page in txn["read_pages"]:
                self.flow("cache", "main", f"copy page {page}", cid=cid, group="copy", size=PAGE, ts=ts)
                continue
            txn["hits"] += 1
            self.cache_hit((txn["file_path"], page))
            self.flow("cache", "main", f"HIT page {page}", kind="ok", cid=cid, group="hit", size=PAGE, ts=ts)

    def finish_txn(self, conn, txn, ts):
        txn["finished"] = ts
        txn["why"] = explain.explain_status(txn)
        conn["active"] = None
        self.flow("main", "ring", f"log record: {txn['status']} {txn['target']}"[:60], cid=conn["id"], group="logrec",
                  ts=ts, ref={"type": "log"})
        if txn["status"] == 200 and txn["method"] == "GET" and txn["content_length"] > PAGE:
            pages = (txn["content_length"] + PAGE - 1) // PAGE
            self.emit("main", f"#{conn['id']} done: {pages} pages, {txn['hits']} cache hits, {txn['misses']} misses, "
                              f"{txn['partial']} partial writes, {txn['eagain']} EAGAIN",
                      ref={"type": "conn", "id": conn["id"]}, ts=ts)
        if self.activate_next(conn, ts) is None:
            conn["state"] = "READING_REQ" if txn["keep_alive"] is not False else "CLOSING"

    def main_close(self, c):
        fd, deco = c.fd(0)
        if fd is None:
            return
        conn = self.conn_for_fd(fd)
        if conn is not None:
            self.close_conn(conn, c.ts)
            return
        if fd in self.file_owner:
            self.file_owner.pop(fd, None)
            return
        entry = self.fds.pop(fd, None)
        if entry is None:
            return
        if entry["kind"] == "listener":
            self.emit("main", "listener closed: no new connections are accepted", kind="phase", ts=c.ts)
            self.flow("main", "listener", "close(listener)", kind="warn", ts=c.ts)
        elif entry["kind"] in ("log", "root", "notify-pipe", "signal-pipe"):
            self.emit("main", f"teardown: closed {entry['label']}", kind="phase", ts=c.ts)

    def close_conn(self, conn, ts):
        txn = conn["active"]
        if conn["peer_closed"]:
            reason = "the client closed its end (recv returned 0)"
        elif txn is not None and txn["finished"] is None and txn["status"] is not None:
            reason = "closed mid-response (client error, send failure, or shutdown deadline)"
            txn["finished"] = ts
            txn["aborted"] = True
        elif self.phase == "draining":
            reason = "shutdown: idle connections are closed, active ones after their response"
        elif conn["txns"] and conn["txns"][-1]["keep_alive"] is False:
            reason = "the response said Connection: close"
        elif conn["txns"] and conn["txns"][-1]["status"] in (400, 405, 413, 414, 431, 501, 505):
            reason = "error responses close the connection"
        else:
            reason = "idle timeout (30 s) or error"
        conn["state"] = "CLOSED"
        conn["closed"] = ts
        conn["close_reason"] = reason
        conn["poll_events"] = None
        self.conn_by_fd.pop(conn["fd"], None)
        self.fds.pop(conn["fd"], None)
        self.conns.pop(conn["id"], None)
        self.closed_conns.appendleft(conn)
        self.emit("main", f"#{conn['id']} closed: {reason}", ref={"type": "conn", "id": conn["id"]}, ts=ts)
        self.flow("main", "client", "close()", kind="close", cid=conn["id"], ts=ts, ref={"type": "conn", "id": conn["id"]})

    def main_read(self, c):
        fd, _ = c.fd(0)
        if c.ret is None or c.ret <= 0:
            return
        if fd == 0:
            text, _ = decode_string(c.args[1]) if len(c.args) > 1 else ("", False)
            auto = text == self.config.get("poll_text")
            if not auto:
                self.emit("admin", f"read {c.ret} bytes from stdin: {text.strip()!r}", kind="admin", ts=c.ts)
                self.flow("stdin", "main", f"read: {text.strip()}"[:60], kind="admin", ts=c.ts, ref={"type": "fd", "id": 0})
            return
        entry = self.fds.get(fd)
        if entry is None:
            return
        if entry["kind"] == "notify-pipe":
            self.worker_idle_if_done()
            self.flow("notify", "main", "poll wakes: job done", group="notify-read", ts=c.ts, ref={"type": "fd", "id": fd})
        elif entry["kind"] == "signal-pipe":
            self.emit("main", f"drained {c.ret} byte(s) from the signal self-pipe", ref={"type": "fd", "fd": fd}, kind="signal", ts=c.ts)
            self.flow("selfpipe", "main", "poll wakes: drain", kind="signal", ts=c.ts, ref={"type": "fd", "id": fd})

    def main_write(self, c):
        fd, _ = c.fd(0)
        entry = self.fds.get(fd)
        if entry is not None and entry["kind"] == "signal-pipe":
            self.emit("kernel", "signal handler wrote 1 byte to the self-pipe (the only thing it does)",
                      ref={"type": "fd", "fd": fd}, kind="signal", ts=c.ts)
            self.flow("main", "selfpipe", "handler: write 1 byte", kind="signal", ts=c.ts, ref={"type": "fd", "id": fd})

    # ----------------------------------------------------------- worker thread

    def set_worker(self, state, detail, ts):
        self.worker["state"] = state
        self.worker["detail"] = detail
        self.worker["since"] = ts
        self.worker["history"].appendleft({"ts": ts, "state": state, "detail": detail})

    def worker_idle_if_done(self):
        if self.worker["state"] != "idle" and self.chain is None:
            self.worker["state"] = "idle"
            self.worker["detail"] = "waiting on its condition variable"

    def on_worker_call(self, c):
        name = c.name
        if name == "openat":
            self.worker_openat(c)
        elif name in ("fstat", "newfstatat"):
            self.worker_fstat(c)
        elif name == "pread64":
            self.worker_pread(c)
        elif name == "write":
            fd, _ = c.fd(0)
            entry = self.fds.get(fd)
            if entry is not None and entry["kind"] == "notify-pipe":
                self.flow("worker", "notify", "write 1 byte", group="notify-write", ts=c.ts, ref={"type": "fd", "id": fd})
            if entry is not None and entry["kind"] == "log" and c.ret and c.ret > 0:
                data, truncated = decode_string(c.args[1]) if len(c.args) > 1 else ("", True)
                lines = data.count("\n")
                self.log["flushes"] += 1
                self.log["last_bytes"] = c.ret
                self.log["last_ts"] = c.ts
                self.worker["jobs"]["log"] += 1
                desc = f"{lines}+ lines" if truncated else f"{lines} line(s)"
                self.set_worker("log", f"appended {c.ret} B ({desc}) to access.log", c.ts)
                self.emit("worker", f"log batch written: {c.ret} B ({desc}) with one write() on an O_APPEND descriptor",
                          ref={"type": "log"}, ts=c.ts)
                self.flow("ring", "worker", f"take {desc}", ts=c.ts, ref={"type": "log"})
                self.flow("worker", "logfile", f"write() {c.ret} B, O_APPEND", ts=c.ts, ref={"type": "log"})
        elif name == "close":
            fd, _ = c.fd(0)
            if self.chain is not None and self.chain.get("final_fd") == fd:
                self.finish_chain(c.ts, closed=True)

    def worker_openat(self, c):
        if len(c.args) < 3:
            return
        dir_fd, dir_deco = parse_fd(c.args[0])
        segment, _ = decode_string(c.args[1])
        flags = c.args[2]
        intermediate = "O_DIRECTORY" in flags
        if self.chain is None:
            self.chain = {"steps": [], "started": c.ts}
            self.worker["jobs"]["open"] += 1
        step = {"dir": dir_deco or str(dir_fd), "segment": segment, "flags": flags,
                "kind": "directory" if intermediate else "file",
                "fd": c.ret if c.ret is not None and c.ret >= 0 else None, "err": c.err}
        self.chain["steps"].append(step)
        path = "/" + "/".join(s["segment"] for s in self.chain["steps"])
        self.set_worker("open", f"openat {path}", c.ts)
        short = "O_DIRECTORY|O_NOFOLLOW" if intermediate else "O_NOFOLLOW|O_NONBLOCK"
        self.flow("worker", "disk", f'openat("{segment}", {short})'[:60], ts=c.ts)
        if c.err:
            self.flow("disk", "worker", f"{segment}: {c.err}", kind="bad", ts=c.ts)
        elif not intermediate:
            self.flow("disk", "worker", f"fd {c.ret}", kind="ok", ts=c.ts)
        if c.err:
            self.finish_chain(c.ts)
        elif not intermediate:
            self.chain["final_fd"] = c.ret
            self.chain["final_path"] = c.ret_deco

    def worker_fstat(self, c):
        if self.chain is None:
            return
        m = STAT_RE.search(c.args[1]) if len(c.args) > 1 else None
        if m:
            self.chain["mode"] = m.group(1)
            self.chain["size"] = int(m.group(2))
            regular = m.group(1).startswith("S_IFREG")
            self.flow("disk", "worker", f"fstat: {m.group(1).split('|')[0]}" + ("" if regular else ", refuse"),
                      kind="ok" if regular else "bad", ts=c.ts)
        if not self.chain.get("mode", "").startswith("S_IFREG"):
            return
        self.finish_chain(c.ts)

    def finish_chain(self, ts, closed=False):
        chain = self.chain
        self.chain = None
        path = "/" + "/".join(s["segment"] for s in chain["steps"])
        conn, txn = self.match_open(path)
        failed = next((s for s in chain["steps"] if s["err"]), None)
        mode = chain.get("mode")
        if failed:
            outcome = f"open of '{failed['segment']}' failed with {failed['err']}"
        elif mode and not mode.startswith("S_IFREG"):
            outcome = f"{mode.split('|')[0]} is not a regular file; closed it"
        else:
            outcome = f"opened as fd {chain.get('final_fd')} ({mode}, {chain.get('size')} B)"
        who = f"#{conn['id']} " if conn else ""
        kind = "bad" if failed or (mode and not mode.startswith("S_IFREG")) else "info"
        self.emit("worker", f"{who}path walk {path}: {outcome}", ref={"type": "conn", "id": conn["id"]} if conn else None,
                  kind=kind, ts=ts)
        self.set_worker("idle", f"finished open of {path}", ts)
        if txn is None:
            return
        txn["open_chain"] = chain["steps"]
        txn["file_mode"] = mode
        txn["file_size"] = chain.get("size")
        if not failed and mode and mode.startswith("S_IFREG"):
            txn["file_path"] = chain.get("final_path") or path
            fd = chain.get("final_fd")
            if fd is not None:
                self.file_owner[fd] = (conn["id"], txn)

    def match_open(self, path):
        candidates = []
        for conn in self.conns.values():
            txn = conn["active"]
            if txn and txn["open_chain"] is None and txn["decoded"] == path:
                candidates.append((txn["started"], conn, txn))
        if not candidates:
            for conn in self.conns.values():
                txn = conn["active"]
                if txn and txn["open_chain"] is None and txn["decoded"]:
                    candidates.append((txn["started"], conn, txn))
        if not candidates:
            return None, None
        candidates.sort(key=lambda item: item[0])
        _, conn, txn = candidates[0]
        return conn, txn

    def worker_pread(self, c):
        fd, deco = c.fd(0)
        owner = self.file_owner.get(fd)
        try:
            length = int(c.args[2])
            offset = int(c.args[3])
        except (IndexError, ValueError):
            return
        page = offset // PAGE
        self.worker["jobs"]["read"] += 1
        self.set_worker("read", f"pread page {page} of {deco or fd} ({length} B at offset {offset})", c.ts)
        self.flow("main", "worker", "job: read page", group="readjob", ts=c.ts)
        self.flow("worker", "disk", f"pread64 page {page}", group="pread", size=length, ts=c.ts)
        if owner is None:
            return
        cid, txn = owner
        txn["read_pages"].append(page)
        txn["misses"] += 1
        conn = self.conns.get(cid)
        if conn is not None and conn["active"] is txn:
            conn["state"] = "WAIT_PAGE"
        kind = self.cache_insert((txn["file_path"], page))
        if kind == "evict":
            self.flow("worker", "cache", f"MISS page {page}: evict LRU, fill", kind="warn", group="evict", size=length,
                      ts=c.ts, ref={"type": "cache"})
        else:
            self.flow("worker", "cache", f"MISS page {page}: fill frame", kind="miss", group="fill", size=length,
                      ts=c.ts, ref={"type": "cache"})

    # ------------------------------------------------------------ cache model

    def cache_touch(self, frame):
        self.cache["tick"] += 1
        self.cache["frames"][frame]["last"] = self.cache["tick"]

    def cache_insert(self, key):
        cache = self.cache
        cache["misses"] += 1
        if key in cache["index"]:
            self.cache_touch(cache["index"][key])
            return "refresh"
        frames = cache["frames"]
        try:
            frame = frames.index(None)
            kind = "insert"
        except ValueError:
            frame = min(range(len(frames)), key=lambda i: frames[i]["last"])
            victim = frames[frame]["key"]
            cache["index"].pop(victim, None)
            cache["evictions"] += 1
            kind = "evict"
        cache["tick"] += 1
        frames[frame] = {"key": key, "last": cache["tick"], "hits": 0}
        cache["index"][key] = frame
        self.flash(frame, kind)
        return kind

    def cache_hit(self, key):
        cache = self.cache
        cache["hits"] += 1
        frame = cache["index"].get(key)
        if frame is None:
            cache["misses"] -= 1
            self.cache_insert(key)
            frame = cache["index"][key]
        frames = cache["frames"]
        frames[frame]["hits"] += 1
        self.cache_touch(frame)
        self.flash(frame, "hit")

    def cache_clear(self):
        cache = self.cache
        cache["frames"] = [None] * cache["capacity"]
        cache["index"] = {}
        for i in range(cache["capacity"]):
            self.flash(i, "flush")

    # ------------------------------------------------------------ children

    def on_child_call(self, child, c):
        name = c.name
        if name == "execve":
            path, _ = decode_string(c.args[0]) if c.args else ("", False)
            argv = re.findall(r'"((?:[^"\\]|\\.)*)"', c.args[1]) if len(c.args) > 1 else []
            if child["command"] is None:
                child["command"] = argv[2] if len(argv) >= 3 else " ".join(argv)
                child["state"] = "running"
                child["setup"].append({"by": "child", "call": c.text(200),
                                       "why": "execve replaces the forked copy with /bin/sh. Every descriptor marked close-on-exec (client sockets, the log, the listener, the pipes) disappears at this moment."})
                self.emit("child", f"pid {child['pid']} exec /bin/sh -c {child['command']!r}",
                          ref={"type": "child", "pid": child["pid"]}, ts=c.ts)
                self.flow("children", "children", f"execve sh -c {child['command']!r}"[:60], ts=c.ts,
                          ref={"type": "child", "id": child["pid"]})
            return
        if name in ("clone", "clone3"):
            if c.ret and c.ret > 0:
                self.descendants.add(c.ret)
            return
        if child["command"] is not None:
            return
        why = {
            "setpgid": "setpgid(0, 0): the child becomes leader of its own process group, so shutdown can signal the command and everything it starts with one kill(-pgid).",
            "rt_sigaction": "SIGPIPE back to SIG_DFL. The server ignores SIGPIPE, and ignored signals survive exec, so without this a pipeline like `yes | head` would misbehave.",
            "rt_sigprocmask": "Clear the signal mask inherited from the parent so the command can be interrupted normally.",
            "dup2": "stdin becomes /dev/null. The child must never read the admin console, which is still the server's stdin.",
        }.get(name)
        if why and not any(s["why"] == why for s in child["setup"]):
            child["setup"].append({"by": "child", "call": c.text(200), "why": why})

    def on_exit(self, e):
        child = self.children.get(e.tid)
        if child is not None:
            child["exited"] = e.ts
            child["state"] = "zombie" if child["reaped"] is None else child["state"]
            child["exit"] = f"exit {e.code}" if e.code is not None else f"killed by {e.signal}"
            self.emit("child", f"pid {e.tid} {child['exit']}; until waitpid() collects it, it is a zombie",
                      ref={"type": "child", "pid": e.tid}, ts=e.ts)
            self.flow("children", "kernel", f"pid {e.tid} {child['exit']}: zombie", kind="warn", ts=e.ts,
                      ref={"type": "child", "id": e.tid})
        elif e.tid == self.main_pid:
            self.phase = "stopped"

    def on_signal(self, s):
        if s.tid != self.main_pid:
            return
        detail = ""
        if s.name == "SIGCHLD":
            pid = re.search(r"si_pid=(\d+)", s.info)
            detail = f" (child pid {pid.group(1)} changed state)" if pid else ""
        self.emit("kernel", f"{s.name} delivered to the main thread{detail}", ref={"type": "signal", "name": s.name},
                  kind="signal", ts=s.ts)
        self.flow("kernel", "main", f"deliver {s.name}", kind="signal", ts=s.ts, ref={"type": "signal", "id": s.name})

    # ----------------------------------------------------- admin console text

    def handle_stdout(self, line, echo=True):
        with self.lock:
            self.version += 1
            stats = self.stats
            if line.startswith("[status] uptime="):
                for key in ("active_clients", "requests_served", "bytes_sent"):
                    m = re.search(key + r"=(\d+)", line)
                    if m:
                        stats[key] = int(m.group(1))
            elif line.startswith("[status] state="):
                m = re.search(r"state=(\w+) io_jobs_in_use=(\d+)/(\d+) log_pending=(\d+) log_written=(\d+) "
                              r"children=(\d+) send_would_block=(\d+)", line)
                if m:
                    stats.update(state=m.group(1), jobs_in_use=int(m.group(2)), job_limit=int(m.group(3)),
                                 children=int(m.group(6)), send_would_block=int(m.group(7)))
                    self.log["pending"] = int(m.group(4))
                    self.log["written"] = int(m.group(5))
            elif line.startswith("[cache] hits="):
                m = re.search(r"hits=(\d+) misses=(\d+) hit_ratio=(\S+) frames_used=(\d+)/(\d+) \S+ evictions=(\d+) epoch=(\d+)", line)
                if m:
                    stats.update(cache_hits=int(m.group(1)), cache_misses=int(m.group(2)), hit_ratio=m.group(3),
                                 frames_used=int(m.group(4)), cache_evictions=int(m.group(6)), epoch=int(m.group(7)))
            elif line.startswith("[cache] flushed"):
                self.cache_clear()
                self.emit("main", "cache flushed: every frame invalidated, epoch incremented so in-flight reads are not cached",
                          ref={"type": "cache"}, kind="phase")
                self.flow("main", "cache", "flush: invalidate all, epoch+1", kind="warn", ref={"type": "cache"})
            elif line.startswith("[shutdown]") and "stopped accepting" in line:
                self.phase = "draining"
                self.emit("main", "shutdown started: " + line.split(":", 1)[1].strip(), kind="phase")
            elif line.startswith("[webshell] Stopped."):
                self.phase = "stopped"
                for k, v in re.findall(r"(\w+)=(\d+)", line):
                    stats["final_" + k] = int(v)
            if echo:
                self.console_line(line)

    # -------------------------------------------------------------- snapshot

    def conn_view(self, conn):
        txn = conn["active"] or (conn["txns"][-1] if conn["txns"] else None)
        view = {"id": conn["id"], "fd": conn["fd"], "peer": conn["peer"], "state": conn["state"],
                "poll": conn["poll_events"], "bytes_in": conn["bytes_in"], "bytes_out": conn["bytes_out"],
                "requests": len(conn["txns"]), "would_block": conn["would_block"], "partial": conn["partial"],
                "closed": conn["closed"], "reason": conn["close_reason"], "log_wait": conn["log_wait"]}
        if txn is not None:
            view["txn"] = {"method": txn["method"], "target": txn["target"], "status": txn["status"],
                           "length": txn["content_length"], "sent": txn["body_sent"], "hits": txn["hits"],
                           "misses": txn["misses"], "done": txn["finished"] is not None}
        return view

    def snapshot(self, feed_after, console_after):
        with self.lock:
            flows = [dict(f) for f in self.flows if f["seq"] > feed_after.get("flow", 0)][-600:]
            self.flow_published = self.flow_seq
            cache = self.cache
            frames = [None if f is None else {"path": f["key"][0], "page": f["key"][1], "hits": f["hits"]}
                      for f in cache["frames"]]
            return {
                "version": self.version,
                "phase": self.phase,
                "pid": self.main_pid,
                "worker_tid": self.worker_tid,
                "uptime": now() - self.started,
                "config": {k: v for k, v in self.config.items() if k != "poll_text"},
                "loop": {"polls": self.loop["polls"], "interest": self.loop["interest"], "ready": self.loop["ready"],
                         "timeout": self.loop["timeout"], "interrupted": self.loop["interrupted"]},
                "fds": [{"fd": e["fd"], "kind": e["kind"], "label": e["label"], "flags": e["flags"]}
                        for e in sorted(self.fds.values(), key=lambda e: e["fd"]) if e["kind"] != "devnull"],
                "conns": [self.conn_view(c) for c in sorted(self.conns.values(), key=lambda c: c["id"])],
                "closed": [self.conn_view(c) for c in list(self.closed_conns)[:8]],
                "worker": {"state": self.worker["state"], "detail": self.worker["detail"], "jobs": self.worker["jobs"],
                           "history": list(self.worker["history"])[:10]},
                "cache": {"capacity": cache["capacity"], "frames": frames, "hits": cache["hits"], "misses": cache["misses"],
                          "evictions": cache["evictions"],
                          "flashes": [f for f in cache["flashes"] if f["seq"] > feed_after.get("flash", 0)]},
                "log": dict(self.log),
                "children": [{"pid": ch["pid"], "command": ch["command"], "state": ch["state"],
                              "exit": ch.get("exit"), "started": ch["started"]}
                             for ch in sorted(self.children.values(), key=lambda ch: -ch["started"])[:10]],
                "stats": dict(self.stats),
                "feed": [e for e in self.feed if e["seq"] > feed_after.get("feed", 0)][-200:],
                "console": [l for l in self.console if l["seq"] > console_after][-200:],
                "flows": flows,
            }

    # --------------------------------------------------------------- inspect

    def inspect(self, kind, key):
        with self.lock:
            if kind == "conn":
                return self.inspect_conn(int(key))
            if kind == "fd":
                return self.inspect_fd(int(key))
            if kind == "child":
                return self.inspect_child(int(key))
            if kind == "worker":
                return self.inspect_worker()
            if kind == "process":
                return self.inspect_process()
            if kind == "cache":
                return self.inspect_cache(int(key) if key not in (None, "") else None)
            if kind == "log":
                return self.inspect_log()
            if kind == "signal":
                return self.inspect_signal(key)
            if kind == "state":
                return {"title": key, "sections": [{"title": "What this state means",
                                                    "text": explain.STATE_WHY.get(key, "")}]}
        return {"title": "Unknown item", "sections": []}

    def live_fd_rows(self, fd):
        live = explain.read_fdinfo(self.main_pid, fd) if self.main_pid else None
        if live is None:
            return {"title": "Live from /proc", "text": "Descriptor is closed now, so /proc has nothing to show."}
        rows = [["/proc/" + str(self.main_pid) + "/fd/" + str(fd), live["target"], "What the kernel says this descriptor refers to."],
                ["fdinfo flags", live["flags_octal"] + " (octal)", "The open-file status flags exactly as the kernel stores them."]]
        for name in live["flags"]:
            rows.append([name, "set", explain.FLAG_WHY.get(name, "")])
        return {"title": "Live from /proc (right now)", "rows": rows}

    def inspect_conn(self, cid):
        conn = self.conns.get(cid) or next((c for c in self.closed_conns if c["id"] == cid), None)
        if conn is None:
            return {"title": f"Connection #{cid}", "sections": [{"title": "Gone", "text": "This connection is no longer tracked."}]}
        sections = []
        state_text = explain.STATE_WHY.get(conn["state"], "")
        if conn["state"] == "READING_REQ" and conn["log_wait"]:
            state_text = "A complete request is buffered but the access-log ring is full, so the server will not start it until a flush frees a slot (log backpressure). Poll interest is 0 meanwhile."
        overview = [["state", conn["state"], state_text],
                    ["poll interest", conn["poll_events"] or "-", explain.POLL_WHY.get(conn["poll_events"] or "", "")],
                    ["peer", conn["peer"], "Client address and port, read from the accepted socket."],
                    ["fd", str(conn["fd"]), "Descriptor numbers are reused after close, so the visualizer tracks connections by accept order (#id)."],
                    ["bytes in / out", f"{conn['bytes_in']} / {conn['bytes_out']}", ""],
                    ["partial writes", str(conn["partial"]), "send() accepted fewer bytes than offered; the remainder stayed staged and was sent later."],
                    ["EAGAIN on send", str(conn["would_block"]), "The kernel send buffer was full; the connection switched to POLLOUT interest instead of blocking."]]
        if conn["close_reason"]:
            overview.append(["closed because", conn["close_reason"], ""])
        sections.append({"title": "Connection", "rows": overview})
        flag_rows = [["O_RDWR", "socket", explain.FLAG_WHY["O_RDWR"]]]
        for flag in ("O_NONBLOCK", "FD_CLOEXEC", "TCP_NODELAY"):
            seen = any(flag in s for s in conn["setup"])
            flag_rows.append([flag, "set" if seen else "not seen", explain.FLAG_WHY[flag]])
        flag_rows.append(["MSG_NOSIGNAL", "on every send()", explain.FLAG_WHY["MSG_NOSIGNAL"]])
        sections.append({"title": "Permissions and flags", "rows": flag_rows})
        sections.append({"title": "How it was set up (system calls)", "code": conn["setup"][:8]})
        if conn["closed"] is None:
            sections.append(self.live_fd_rows(conn["fd"]))
        for txn in reversed(conn["txns"][-6:]):
            sections.append(self.txn_section(txn))
        return {"title": f"Connection #{cid} from {conn['peer']}", "sections": sections}

    def txn_section(self, txn):
        rows = [["request", txn["request_line"], "Exactly as received (decoded from the recv() buffer)."],
                ["status", str(txn["status"]) if txn["status"] else "pending", txn["why"] or explain.explain_status(txn)]]
        if txn["decode_status"] == 0:
            rows.append(["decoded path", txn["decoded"], "After percent-decoding once and appending index.html for a trailing '/'."])
        elif txn["decode_why"]:
            rows.append(["path check", f"rejected ({txn['decode_status']})", txn["decode_why"]])
        if txn["status"]:
            rows.append(["Content-Length", str(txn["content_length"]), "Framing: the client knows exactly where this response ends, which is what makes keep-alive possible."])
            rows.append(["keep-alive", {True: "yes", False: "no (close)", None: "?"}[txn["keep_alive"]],
                         "HTTP/1.1 stays open unless the client says Connection: close; HTTP/1.0 closes unless it asks for keep-alive; errors that may leave unread bytes always close."])
        if txn["method"] == "GET" and txn["status"] == 200 and txn["content_length"]:
            pages = (txn["content_length"] + PAGE - 1) // PAGE
            rows.append(["pages", f"{pages} x 4 KB: {txn['hits']} hit, {txn['misses']} miss",
                         "Hits were copied from a cached frame by the main thread with no system call; misses show up as pread() calls on the worker thread."])
            rows.append(["body sent", f"{txn['body_sent']} / {txn['content_length']} B", ""])
        if txn.get("aborted"):
            rows.append(["aborted", "yes", "The connection closed before the body finished; the access log records only the bytes actually sent."])
        section = {"title": f"Request {txn['n']}: {txn['method']} {txn['target']}", "rows": rows}
        if txn["open_chain"]:
            section["chain"] = [{"call": f"openat({s['dir']}, \"{s['segment']}\", {s['flags']})",
                                 "result": (f"fd {s['fd']}" if s["fd"] is not None else s["err"]),
                                 "flags": explain.decode_open_flags(s["flags"], file_open=True),
                                 "ok": s["err"] is None} for s in txn["open_chain"]]
            if txn["file_mode"]:
                section["chain"].append({"call": "fstat(fd)", "result": f"{txn['file_mode']}, {txn['file_size']} B",
                                         "flags": [("S_ISREG check", "Only regular files are served; directories, FIFOs and devices get 403.")],
                                         "ok": txn["file_mode"].startswith("S_IFREG")})
        if txn["file_path"]:
            section["file"] = self.file_perm_rows(txn["file_path"])
        return section

    def server_ids(self):
        status = explain.read_task_status(self.main_pid) if self.main_pid else None
        if not status:
            return os.getuid(), set(os.getgroups()) | {os.getgid()}
        uid = int(status["Uid"].split()[1])
        gids = {int(g) for g in status.get("Groups", "").split()} | {int(status["Gid"].split()[1])}
        return uid, gids

    def file_perm_rows(self, path):
        try:
            st = os.stat(path)
        except OSError as exc:
            return [["stat", exc.strerror, ""]]
        uid, gids = self.server_ids()
        ok, which = explain.server_can_read(st, uid, gids)
        return [["mode", stat.filemode(st.st_mode) + f" ({oct(st.st_mode & 0o777)})",
                 "Owner, group and other permission bits on the file itself."],
                ["owner", f"{explain.user_name(st.st_uid)}:{explain.group_name(st.st_gid)}", ""],
                ["server runs as", explain.user_name(uid), "The kernel checks the file's bits against this user when the worker calls openat()."],
                ["readable by server", "yes" if ok else "no", which],
                ["inode / size", f"{st.st_ino} / {st.st_size} B",
                 "The page cache keys frames by device, inode, size and modification time, so an edited file never serves stale pages."]]

    def inspect_fd(self, fd):
        entry = self.fds.get(fd)
        if entry is None:
            return {"title": f"fd {fd}", "sections": [self.live_fd_rows(fd)]}
        if entry["kind"] == "client" and "conn" in entry:
            return self.inspect_conn(entry["conn"])
        rows = []
        for flag in entry["flags"]:
            rows.append([flag, "set", explain.FLAG_WHY.get(flag, "")])
        purpose = {
            "listener": "The listening TCP socket. It is nonblocking, so accept() returns EAGAIN when the backlog is empty instead of stalling; the loop stops polling it while draining or when all 64 client slots are used.",
            "root": "The document root directory. Every file is opened relative to this descriptor with openat(), one path component at a time.",
            "log": "The access log. Only the worker thread writes to it, in batches, so a slow disk never blocks the event loop.",
            "notify-pipe": "Completion channel from the worker thread to the event loop. A byte here means 'jobs finished, collect them'; both ends are nonblocking so neither side can stall.",
            "signal-pipe": "Self-pipe for signals. The handler's only action is writing a byte, which is async-signal-safe; the loop then does the real work outside signal context.",
        }.get(entry["kind"], "")
        sections = [{"title": "What it is", "text": purpose}]
        if rows:
            sections.append({"title": "Permissions and flags", "rows": rows})
        if entry.get("path"):
            sections.append({"title": "File permissions", "rows": self.file_perm_rows(entry["path"])})
        sections.append({"title": "How it was set up (system calls)", "code": entry["history"][:10]})
        sections.append(self.live_fd_rows(fd))
        return {"title": f"fd {fd}: {entry['label']}", "sections": sections}

    def inspect_child(self, pid):
        child = self.children.get(pid)
        if child is None:
            return {"title": f"pid {pid}", "sections": []}
        rows = [["command", child["command"] or "(not exec'd yet)", "Run as /bin/sh -c <command>."],
                ["state", child["state"], {"forked": "Between fork and exec.", "running": "Running /bin/sh; the server keeps serving because it never waits for it synchronously.",
                                          "zombie": "Exited but not yet reaped: the kernel keeps its exit status until the parent calls waitpid().",
                                          "reaped": "Exit status collected by waitpid(-1, WNOHANG) after SIGCHLD; nothing left in the process table."}.get(child["state"], "")],
                ["exit", child.get("exit") or "-", ""]]
        status = explain.read_task_status(pid)
        sections = [{"title": "Diagnostic process", "rows": rows}]
        if status:
            fd0 = None
            try:
                fd0 = os.readlink(f"/proc/{pid}/fd/0")
            except OSError:
                pass
            sections.append({"title": "Live from /proc (right now)", "rows": [
                ["uid", status["Uid"].split()[0] + f" ({explain.user_name(int(status['Uid'].split()[0]))})", "Same user as the server: exec gives no extra privilege."],
                ["stdin", fd0 or "?", "Redirected to /dev/null with dup2 before exec."],
                ["ignored signals", ", ".join(explain.signal_names(status["SigIgn"])) or "none", "SIGPIPE was reset to default, so it should not appear here."],
                ["blocked signals", ", ".join(explain.signal_names(status["SigBlk"])) or "none", "The mask was cleared before exec."],
                ["process group", self.read_pgid(pid), "Its own group (pgid = pid), so kill(-pgid) reaches the whole command."]]})
        sections.append({"title": "Setup between fork and exec", "steps": child["setup"]})
        return {"title": f"exec child pid {pid}", "sections": sections}

    @staticmethod
    def read_pgid(pid):
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            return fields[2]
        except (OSError, IndexError):
            return "?"

    def inspect_worker(self):
        sections = [{"title": "I/O worker thread", "rows": [
            ["tid", str(self.worker_tid), "A second thread in the same process: same memory and descriptor table, its own stack and signal mask."],
            ["state", self.worker["state"], self.worker["detail"]],
            ["jobs seen", f"open {self.worker['jobs']['open']}, read {self.worker['jobs']['read']}, log {self.worker['jobs']['log']}",
             "Opens and page reads can block on disk, so they run here instead of in the event loop."],
            ["handoff", "mutex + condition variable", "The main thread pushes jobs into a bounded ring under a mutex and signals the condition variable; the worker waits in a while loop, so spurious wakeups are harmless. Results come back through a second ring and a byte on the notify pipe."]]}]
        status = explain.read_task_status(self.main_pid, self.worker_tid) if self.worker_tid else None
        if status:
            sections.append({"title": "Live signal mask from /proc", "rows": [
                ["blocked", ", ".join(explain.signal_names(status["SigBlk"])) or "none",
                 "Blocked here so the kernel delivers process signals to the event-loop thread, whose poll() is set up to react to them."]]})
        if self.worker_block_mask:
            sections.append({"title": "How the mask was set", "text": "rt_sigprocmask(SIG_BLOCK, [" + " ".join(self.worker_block_mask) +
                             "]) right before pthread_create, then restored in the main thread. A new thread inherits its creator's mask."})
        sections.append({"title": "Recent work", "rows": [[time.strftime("%H:%M:%S", time.localtime(h["ts"])), h["state"], h["detail"]]
                                                          for h in list(self.worker["history"])[:12]]})
        return {"title": "I/O worker thread", "sections": sections}

    def inspect_process(self):
        status = explain.read_task_status(self.main_pid) if self.main_pid else None
        rows = []
        if status:
            uid = int(status["Uid"].split()[0])
            rows = [["pid", str(self.main_pid), ""],
                    ["user", explain.user_name(uid), "An ordinary user: the port is unprivileged (>= 1024) so no root is needed, and every file check is done against this user."],
                    ["effective capabilities", status.get("CapEff", "?"), "All zero means no special privileges at all."],
                    ["threads", status.get("Threads", "?"), "The event-loop thread plus the I/O worker."],
                    ["ignored signals", ", ".join(explain.signal_names(status["SigIgn"])) or "none", explain.SIGNAL_WHY["SIGPIPE"]],
                    ["caught signals", ", ".join(explain.signal_names(status["SigCgt"])) or "none", "Handled by on_signal, which only writes to the self-pipe."],
                    ["open descriptors", str(len(os.listdir(f"/proc/{self.main_pid}/fd"))) if os.path.isdir(f"/proc/{self.main_pid}/fd") else "?",
                     "Constant at idle: every descriptor opened for a request is closed when it finishes."]]
        sig_rows = [[name, info["disposition"] + (" " + info["flags"] if "NOCLDSTOP" in info["flags"] else ""), info["why"]]
                    for name, info in sorted(self.signals.items())]
        return {"title": f"webshell process {self.main_pid}", "sections": [
            {"title": "Process", "rows": rows},
            {"title": "Signal dispositions (from rt_sigaction at startup)", "rows": sig_rows},
            {"title": "Startup, system call by system call", "steps": [{"by": "main", "call": s["call"], "why": s["why"]} for s in self.setup if s["why"]]}]}

    def inspect_cache(self, frame):
        cache = self.cache
        rows = [["capacity", f"{cache['capacity']} frames x 4096 B", "One page-aligned pool from posix_memalign; each frame holds one 4 KB page of one file."],
                ["policy", "LRU", "On a miss with no free frame, the least recently used frame is evicted."],
                ["visualizer counts", f"hits {cache['hits']}, misses {cache['misses']}, evictions {cache['evictions']}",
                 "Reconstructed from the trace: a page sent without a pread() was a hit."],
                ["server counts", f"hits {self.stats.get('cache_hits', '?')}, misses {self.stats.get('cache_misses', '?')}, evictions {self.stats.get('cache_evictions', '?')}",
                 "Authoritative numbers from the admin `cache stats` command, polled every second."]]
        sections = [{"title": "Page cache", "rows": rows}]
        if frame is not None and 0 <= frame < len(cache["frames"]) and cache["frames"][frame]:
            f = cache["frames"][frame]
            sections.insert(0, {"title": f"Frame {frame}", "rows": [
                ["file", f["key"][0], ""], ["page", f"{f['key'][1]} (bytes {f['key'][1] * PAGE}-{f['key'][1] * PAGE + PAGE - 1})", ""],
                ["hits", str(f["hits"]), "Times this frame was served without touching the disk."],
                ["LRU age", str(cache["tick"] - f["last"]), "Accesses since this frame was last used; the largest age is evicted next."]]})
            sections.insert(1, {"title": "File permissions", "rows": self.file_perm_rows(f["key"][0])})
        return {"title": "Page cache" if frame is None else f"Cache frame {frame}", "sections": sections}

    def inspect_log(self):
        log = self.log
        entry = next((e for e in self.fds.values() if e["kind"] == "log"), None)
        rows = [["ring capacity", str(log["capacity"]), "Fixed array of 768-byte records; no allocation per request."],
                ["pending", str(log["pending"]), "Records waiting in the ring (from `status`)."],
                ["written", str(log["written"]), "Records the worker has appended to the file."],
                ["flushes seen", str(log["flushes"]), "A batch goes to the worker every second, or as soon as the ring is half full; one batch in flight at a time."],
                ["backpressure", "slot reserved before work starts", "A request only starts once it has a reserved log slot, so a record is never dropped; if the ring is full the request waits."]]
        sections = [{"title": "Access log ring buffer", "rows": rows}]
        if entry:
            sections.append({"title": "Permissions and flags", "rows": [[f, "set", explain.FLAG_WHY.get(f, "")] for f in entry["flags"]]})
            if entry.get("path"):
                sections.append({"title": "File permissions", "rows": self.file_perm_rows(entry["path"])})
            try:
                with open(entry["path"], "rb") as f:
                    f.seek(0, 2)
                    size = f.tell()
                    f.seek(max(0, size - 2000))
                    tail = f.read().decode("utf-8", "replace").splitlines()[-8:]
                sections.append({"title": "Last lines in access.log", "code": tail})
            except (OSError, TypeError):
                pass
        return {"title": "Access log", "sections": sections}

    def inspect_signal(self, name):
        info = self.signals.get(name, {})
        return {"title": name, "sections": [{"title": "How the server handles it", "rows": [
            ["disposition", info.get("disposition", "default"), explain.SIGNAL_WHY.get(name, "")]]}]}

    # ------------------------------------------------------------ doc root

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
                items.append({"path": "/" + rel, "mode": stat.filemode(lst.st_mode), "size": lst.st_size,
                              "owner": explain.user_name(lst.st_uid), "status": code, "why": why})
                if len(items) >= 200:
                    return items
        return items
