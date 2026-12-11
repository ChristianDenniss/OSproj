#!/usr/bin/env python3
"""Start webshell-release and serve webshell live (viz/static/build + /api)."""

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

VIZ_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(VIZ_DIR)
sys.path.insert(0, VIZ_DIR)

from state import DashboardState  # noqa: E402

POLL_TEXT = "status\ncache stats\n"
STATIC_DIR = os.path.join(VIZ_DIR, "static")
UI_BUILD = os.path.join(STATIC_DIR, "build")
UI_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".woff2": "font/woff2",
}
BIG_SIZE = 8 * 1024 * 1024


def ui_build_path(url_path):
    if url_path.startswith("/api/"):
        return None
    if not os.path.isdir(UI_BUILD):
        return None
    rel = url_path.lstrip("/") or "index.html"
    root = os.path.realpath(UI_BUILD)
    full = os.path.realpath(os.path.join(UI_BUILD, rel))
    if not full.startswith(root + os.sep) and full != root:
        return None
    if os.path.isfile(full):
        return full
    index = os.path.join(UI_BUILD, "index.html")
    ext = os.path.splitext(rel)[1].lower()
    if ext and ext not in (".html",) and ext in UI_MIME:
        return None
    if os.path.isfile(index):
        return index
    return None


def send_ui_file(handler, path):
    ext = os.path.splitext(path)[1].lower()
    ctype = UI_MIME.get(ext, "application/octet-stream")
    with open(path, "rb") as f:
        body = f.read()
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def build_demo_root(tmp):
    root = os.path.join(tmp, "www")
    shutil.copytree(os.path.join(PROJECT, "www"), root)
    os.makedirs(os.path.join(root, "sub"))
    with open(os.path.join(root, "sub", "page.html"), "w") as f:
        f.write("<!DOCTYPE html>\n<p>A page one directory down.</p>\n")
    with open(os.path.join(root, "big.bin"), "wb") as f:
        f.write(os.urandom(BIG_SIZE))
    with open(os.path.join(tmp, "secret.txt"), "w") as f:
        f.write("outside the document root\n")
    os.symlink("../secret.txt", os.path.join(root, "link_to_secret.txt"))
    os.symlink("sub", os.path.join(root, "linkdir"))
    os.mkfifo(os.path.join(root, "pipe.fifo"))
    private = os.path.join(root, "private.html")
    with open(private, "w") as f:
        f.write("<p>nobody may read this</p>\n")
    os.chmod(private, 0o000)
    return root


def option_value(args, flag, default):
    for i, arg in enumerate(args):
        if arg == flag and i + 1 < len(args):
            return int(args[i + 1])
        if arg.startswith(flag) and len(arg) > len(flag):
            return int(arg[len(flag) :])
    return default


_HTTP_REASON = {
    200: "OK",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Content Too Large",
    414: "URI Too Long",
    431: "Request Header Fields Too Large",
    501: "Not Implemented",
    503: "Service Unavailable",
    505: "HTTP Version Not Supported",
}


def read_response(sock, head_only=False):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            return None, data
        data += chunk
    head, body = data.split(b"\r\n\r\n", 1)
    status = int(head.split(b" ", 2)[1])
    length = 0
    for line in head.split(b"\r\n")[1:]:
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1].strip())
    if head_only:
        return status, body
    if length > 0:
        while len(body) < length:
            chunk = sock.recv(65536)
            if not chunk:
                break
            body += chunk
        body = body[:length]
    else:
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            body += chunk
    return status, body


def _http_response_detail(status: int, body: bytes) -> str:
    phrase = _HTTP_REASON.get(status, "")
    label = f"{status} {phrase}".strip()
    if not body:
        return label
    text = body.decode("utf-8", "replace").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > 56:
        text = text[:53] + "..."
    nbytes = len(body)
    if text:
        return f"{label}, {nbytes} Bytes — {text}"
    return f"{label}, {nbytes} Bytes"


def raw_request(method, path, extra=""):
    return f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n{extra}\r\n".encode()


def _port_taken(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
        except OSError:
            return True
        return False


def _require_free_ports(http_port: int, ui_port: int) -> None:
    taken = []
    if _port_taken("0.0.0.0", http_port):
        taken.append(f"webshell HTTP {http_port}")
    if _port_taken("127.0.0.1", ui_port):
        taken.append(f"webshell live {ui_port}")
    if not taken:
        return
    print(f"[live-view] port in use ({', '.join(taken)}). try: make stop", file=sys.stderr)
    sys.exit(1)


def _wait_for_webshell(view: "LiveView", http_port: int, timeout_s: float = 4.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if view.server.poll() is not None:
            print(f"[live-view] webshell died on startup (port {http_port}?)", file=sys.stderr)
            sys.exit(1)
        if view.state.phase == "running":
            return
        time.sleep(0.05)
    if view.server.poll() is not None:
        print("[live-view] webshell failed to start", file=sys.stderr)
        sys.exit(1)


class LiveView:
    def __init__(self, opts):
        self.opts = opts
        self.tmp = tempfile.mkdtemp(prefix="webshell-viz-")
        self.server = None
        self.stdin_lock = threading.Lock()
        self.suppress = {"status": 0, "cache": 0}
        self.suppress_lock = threading.Lock()
        self.stopping = False

    def find_binary(self):
        if self.opts.binary:
            return os.path.abspath(self.opts.binary)
        print("[live-view] building webshell-release (make release) ...")
        subprocess.run(["make", "-s", "release"], cwd=PROJECT, check=True)
        return os.path.join(PROJECT, "webshell-release")

    def start(self):
        binary = self.find_binary()
        if self.opts.root:
            root = os.path.abspath(self.opts.root)
        else:
            root = build_demo_root(self.tmp)
        log_path = os.path.join(self.tmp, "access.log")
        extra = self.opts.server_args
        config = {
            "port": self.opts.port,
            "ui_port": self.opts.ui_port,
            "root_abs": root,
            "log_path": log_path,
            "binary": binary,
            "cache_frames": option_value(extra, "-c", 64),
            "log_capacity": option_value(extra, "-q", 256),
            "job_limit": option_value(extra, "-j", 32),
            "demo_root": not self.opts.root,
        }
        self.state = DashboardState(config)

        argv = [binary, "-p", str(self.opts.port), "-r", root, "-l", log_path] + extra
        self.server = subprocess.Popen(
            argv,
            cwd=self.tmp,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            start_new_session=True,
        )
        self.state.set_server_pid(self.server.pid)
        threading.Thread(target=self.read_stdout, daemon=True).start()
        threading.Thread(target=self.poll_status, daemon=True).start()

    def read_stdout(self):
        for raw in iter(self.server.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\n")
            echo = True
            with self.suppress_lock:
                if line.startswith("[status]") and self.suppress["status"] > 0:
                    self.suppress["status"] -= 1
                    echo = False
                elif line.startswith("[cache] hits=") and self.suppress["cache"] > 0:
                    self.suppress["cache"] -= 1
                    echo = False
            self.state.handle_stdout(line, echo=echo)
            if echo:
                print("[server] " + line)
        with self.state.lock:
            self.state.console_line("server process exited", source="server")

    def send_stdin(self, text):
        with self.stdin_lock:
            if self.server is None or self.server.poll() is not None:
                return False
            try:
                self.server.stdin.write(text.encode())
                return True
            except (BrokenPipeError, OSError):
                return False

    def poll_status(self):
        while self.server and self.server.poll() is None and not self.stopping:
            time.sleep(1.0)
            if self.state.phase not in ("running", "draining"):
                continue
            with self.suppress_lock:
                self.suppress["status"] += 2
                self.suppress["cache"] += 1
            if not self.send_stdin(POLL_TEXT):
                return
            with self.state.lock:
                self.state.drain_access_log()

    def ui_activity(self, kind: str, text: str, detail: str | None = None):
        with self.state.lock:
            self.state.activity_line(kind, text, detail)

    def ui_console(self, text):
        with self.state.lock:
            self.state.version += 1
            self.state.console_line(text, source="ui")

    def run_request(self, kind):
        threading.Thread(target=self._run_request, args=(kind,), daemon=True).start()

    def _run_request(self, kind):
        port = self.opts.port
        log = self.ui_activity
        try:
            if kind == "keepalive":
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    results = []
                    for path in ("/index.html", "/style.css", "/app.js"):
                        s.sendall(raw_request("GET", path))
                        status, body = read_response(s)
                        results.append(f"{path} {status}")
                        log("http", f"GET {path}", _http_response_detail(status, body or b""))
                log("system", "keep-alive on one TCP connection", ", ".join(results))
            elif kind == "pipeline":
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    s.sendall(raw_request("GET", "/data.json") + raw_request("HEAD", "/logo.png"))
                    first_st, first_body = read_response(s)
                    second_st, _ = read_response(s, head_only=True)
                log("http", "GET /data.json (pipelined)", _http_response_detail(first_st, first_body or b""))
                log("http", "HEAD /logo.png (pipelined)", str(second_st))
            elif kind == "burst":
                statuses = []
                lock = threading.Lock()

                def one():
                    with socket.create_connection(("127.0.0.1", port), timeout=15) as s:
                        s.sendall(raw_request("GET", "/logo.png", "Connection: close\r\n"))
                        status, _ = read_response(s)
                    with lock:
                        statuses.append(status)

                threads = [threading.Thread(target=one) for _ in range(20)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                log("system", "burst ×20 GET /logo.png", f"{statuses.count(200)}×200")
            elif kind == "slow":
                self.slow_reader(log)
            elif kind == "idle":
                s = socket.create_connection(("127.0.0.1", port), timeout=10)
                log("system", "idle TCP connection (no HTTP bytes)", "30s server idle timeout")
                time.sleep(35)
                s.close()
            else:
                method, path = kind.split(" ", 1)
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    s.sendall(raw_request(method, path, "Connection: close\r\n"))
                    status, body = read_response(s, head_only=(method == "HEAD"))
                if status is None:
                    log("http", f"{method} {path}", "no response")
                elif method == "HEAD":
                    log("http", f"{method} {path}", _http_response_detail(status, b""))
                else:
                    log("http", f"{method} {path}", _http_response_detail(status, body or b""))
        except OSError as exc:
            log("system", f"demo request failed: {kind}", str(exc))

    def slow_reader(self, log):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        s.settimeout(30)
        s.connect(("127.0.0.1", self.opts.port))
        s.sendall(raw_request("GET", "/big.bin", "Connection: close\r\n"))
        log("http", "GET /big.bin", "slow reader")
        log("system", "slow reader", "256 B every 20 ms → send_would_block")
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            chunk = s.recv(256)
            if not chunk:
                break
            time.sleep(0.02)
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
        s.close()
        log("system", "slow reader finished", None)

    def stop(self):
        if self.stopping:
            return
        self.stopping = True
        if self.server and self.server.poll() is None:
            print("[live-view] sending 'shutdown' to the server ...")
            self.send_stdin("shutdown\n")
            try:
                self.server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.server.send_signal(signal.SIGTERM)
                try:
                    self.server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.server.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)


def make_handler(view: LiveView):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def send_json(self, payload, code=200):
            body = json.dumps(payload, default=list).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path == "/api/snapshot":
                    self.send_json(
                        view.state.snapshot(
                            int(query.get("console", 0)),
                            int(query.get("since", 0)),
                        )
                    )
                elif url.path == "/api/inspect":
                    self.send_json(view.state.inspect(query.get("type"), query.get("key")))
                elif url.path == "/api/activity":
                    after = int(query.get("after", 0))
                    self.send_json(view.state.activity_since(after))
                elif url.path == "/api/docroot":
                    self.send_json(view.state.doc_root_listing())
                elif url.path.startswith("/api/"):
                    self.send_json({"error": "not found"}, 404)
                else:
                    built = ui_build_path(url.path)
                    if built:
                        send_ui_file(self, built)
                    else:
                        self.send_json({"error": "not found"}, 404)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                try:
                    self.send_json({"error": str(exc)}, 500)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length) if length else b"{}"
                payload = json.loads(raw or b"{}")
                if self.path == "/api/command":
                    text = payload.get("text", "").strip()
                    if text:
                        view.ui_console("> " + text)
                        view.send_stdin(text + "\n")
                    self.send_json({"ok": True})
                elif self.path == "/api/request":
                    view.run_request(payload.get("kind", "GET /"))
                    self.send_json({"ok": True})
                else:
                    self.send_json({"error": "not found"}, 404)
            except json.JSONDecodeError:
                self.send_json({"error": "invalid json"}, 400)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                try:
                    self.send_json({"error": str(exc)}, 500)
                except (BrokenPipeError, ConnectionResetError):
                    pass

    return Handler


def main():
    if not os.path.isdir(UI_BUILD):
        sys.exit("UI not built. Run:  make viz-ui")

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8088, help="webshell HTTP port")
    parser.add_argument("--ui-port", type=int, default=8090, help="webshell live UI port")
    parser.add_argument("--root", help="document root (default: demo tree with edge cases)")
    parser.add_argument("--binary", help="webshell binary (default: build webshell-release)")
    parser.add_argument("server_args", nargs="*", help="extra webshell flags after --")
    opts = parser.parse_args()

    def interrupt(signo, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    _require_free_ports(opts.port, opts.ui_port)
    view = LiveView(opts)
    view.start()
    _wait_for_webshell(view, opts.port)
    ui = ThreadingHTTPServer(("127.0.0.1", opts.ui_port), make_handler(view))
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    print(f"[live-view] webshell HTTP:  http://127.0.0.1:{opts.port}/")
    print(f"[live-view] webshell live:  http://127.0.0.1:{opts.ui_port}/")
    print("[live-view] Ctrl+C to stop")

    try:
        while view.server.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        view.stop()
        ui.shutdown()


if __name__ == "__main__":
    main()