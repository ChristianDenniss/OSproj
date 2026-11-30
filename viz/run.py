#!/usr/bin/env python3
"""Live visualizer for webshell.

Runs the unmodified server under strace and shows, in a browser, what each
thread, connection, cache frame, log batch and child process is doing, with
the permissions, flags and reasons behind every decision.

    python3 viz/run.py                  demo document root with edge-case files
    python3 viz/run.py --root www       serve the real www/ instead
    python3 viz/run.py -- -c 8 -q 16    extra arguments go to webshell

Then open the printed URL. Ctrl+C shuts the server down gracefully.
Requires strace (sudo apt install strace). Slows the server a lot; never benchmark with it.
"""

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

from model import Model  # noqa: E402
from tracer import TraceParser, strace_command  # noqa: E402

POLL_TEXT = "status\ncache stats\n"
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/diagram.js": ("diagram.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
BIG_SIZE = 8 * 1024 * 1024


def build_demo_root(tmp):
    """A copy of www/ plus files that exercise every refusal path."""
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
            return int(arg[len(flag):])
    return default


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
            length = int(line.split(b":", 1)[1])
    if head_only:
        return status, body
    while len(body) < length:
        chunk = sock.recv(65536)
        if not chunk:
            break
        body += chunk
    return status, body[length:]


def raw_request(method, path, extra=""):
    return f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n{extra}\r\n".encode()


class Visualizer:
    def __init__(self, opts):
        self.opts = opts
        self.tmp = tempfile.mkdtemp(prefix="webshell-viz-")
        self.server = None
        self.stdin_lock = threading.Lock()
        self.suppress = {"status": 0, "cache": 0}
        self.suppress_lock = threading.Lock()
        self.stopping = False

    # ------------------------------------------------------------- startup

    def find_strace(self):
        strace = self.opts.strace or shutil.which("strace")
        if not strace:
            sys.exit("strace is not installed. Install it with:  sudo apt install strace")
        return strace

    def find_binary(self):
        if self.opts.binary:
            return os.path.abspath(self.opts.binary)
        print("[viz] building webshell-release (make release) ...")
        subprocess.run(["make", "-s", "release"], cwd=PROJECT, check=True)
        return os.path.join(PROJECT, "webshell-release")

    def start(self):
        strace = self.find_strace()
        binary = self.find_binary()
        if self.opts.root:
            root = os.path.abspath(self.opts.root)
        else:
            root = build_demo_root(self.tmp)
        log_path = os.path.join(self.tmp, "access.log")
        extra = self.opts.server_args
        config = {"port": self.opts.port, "root_abs": root, "log_path": log_path, "binary": binary,
                  "cache_frames": option_value(extra, "-c", 64), "log_capacity": option_value(extra, "-q", 256),
                  "job_limit": option_value(extra, "-j", 32), "demo_root": not self.opts.root, "poll_text": POLL_TEXT}
        self.model = Model(config)

        fifo = os.path.join(self.tmp, "trace.fifo")
        os.mkfifo(fifo)
        threading.Thread(target=self.read_trace, args=(fifo,), daemon=True).start()

        argv = [binary, "-p", str(self.opts.port), "-r", root, "-l", log_path] + extra
        # A separate session keeps the terminal's Ctrl+C away from strace and the server;
        # the visualizer shuts the server down with the admin command instead.
        self.server = subprocess.Popen(strace_command(strace, fifo, argv), cwd=self.tmp, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
                                       start_new_session=True)
        threading.Thread(target=self.read_stdout, daemon=True).start()
        threading.Thread(target=self.poll_status, daemon=True).start()

    def read_trace(self, fifo):
        parser = TraceParser()
        with open(fifo, "r", errors="replace") as f:
            for line in f:
                try:
                    record = parser.feed(line)
                    if record is not None:
                        self.model.handle(record)
                except Exception as exc:  # noqa: BLE001 - one odd line must not stop the view
                    print(f"[viz] could not interpret trace line ({exc}): {line[:160]!r}")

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
            self.model.handle_stdout(line, echo)
            if echo:
                print("[server] " + line)
        self.model.console_line("server process exited", source="viz")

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
        while self.server.poll() is None and not self.stopping:
            time.sleep(1.0)
            if self.model.phase not in ("running", "draining"):
                continue
            with self.suppress_lock:
                self.suppress["status"] += 2
                self.suppress["cache"] += 1
            if not self.send_stdin(POLL_TEXT):
                return

    # ---------------------------------------------------------- test traffic

    def run_request(self, kind):
        threading.Thread(target=self._run_request, args=(kind,), daemon=True).start()

    def _run_request(self, kind):
        port = self.opts.port
        say = lambda text: self.model_console(text)  # noqa: E731
        try:
            if kind == "keepalive":
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    results = []
                    for path in ("/index.html", "/style.css", "/app.js"):
                        s.sendall(raw_request("GET", path))
                        status, _ = read_response(s)
                        results.append(f"{path} {status}")
                say("keep-alive, one connection: " + ", ".join(results))
            elif kind == "pipeline":
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    s.sendall(raw_request("GET", "/data.json") + raw_request("HEAD", "/logo.png"))
                    first, _ = read_response(s)
                    second, _ = read_response(s, head_only=True)
                say(f"pipelined two requests in one send(): {first}, {second}")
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
                say(f"burst of 20 parallel connections: {statuses.count(200)} x 200")
            elif kind == "slow":
                self.slow_reader(say)
            elif kind == "idle":
                s = socket.create_connection(("127.0.0.1", port), timeout=10)
                say("opened an idle connection that sends nothing; the server times it out after 30 s")
                time.sleep(35)
                s.close()
            else:
                method, path = kind.split(" ", 1)
                with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
                    s.sendall(raw_request(method, path, "Connection: close\r\n"))
                    status, body = read_response(s, head_only=(method == "HEAD"))
                say(f"{method} {path} -> {status}")
        except OSError as exc:
            say(f"request '{kind}' failed: {exc}")

    def slow_reader(self, say):
        path = "/big.bin"
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        s.settimeout(30)
        s.connect(("127.0.0.1", self.opts.port))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        s.sendall(raw_request("GET", path, "Connection: close\r\n"))
        say("slow reader: tiny receive buffer, reading 256 B every 20 ms, so the server's sends fill up")
        received = 0
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            chunk = s.recv(256)
            if not chunk:
                break
            received += len(chunk)
            time.sleep(0.02)
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            received += len(chunk)
        s.close()
        say(f"slow reader finished: {received} bytes including headers")

    def model_console(self, text):
        with self.model.lock:
            self.model.version += 1
            self.model.console_line(text, source="viz")

    # --------------------------------------------------------------- shutdown

    def stop(self):
        if self.stopping:
            return
        self.stopping = True
        if self.server and self.server.poll() is None:
            print("[viz] sending 'shutdown' to the server ...")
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


def make_handler(viz):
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
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path in STATIC:
                name, ctype = STATIC[url.path]
                with open(os.path.join(VIZ_DIR, "static", name), "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif url.path == "/api/snapshot":
                after = {"feed": int(query.get("feed", 0)), "flash": int(query.get("flash", 0)),
                         "flow": int(query.get("flow", 0))}
                self.send_json(viz.model.snapshot(after, int(query.get("console", 0))))
            elif url.path == "/api/inspect":
                self.send_json(viz.model.inspect(query.get("type"), query.get("key")))
            elif url.path == "/api/docroot":
                self.send_json(viz.model.doc_root_listing())
            else:
                self.send_json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/command":
                text = payload.get("text", "").strip()
                if text:
                    viz.model_console("> " + text)
                    viz.send_stdin(text + "\n")
                self.send_json({"ok": True})
            elif self.path == "/api/request":
                viz.run_request(payload.get("kind", "GET /"))
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "not found"}, 404)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8080, help="port for webshell (default 8080)")
    parser.add_argument("--ui-port", type=int, default=8090, help="port for the visualizer page (default 8090)")
    parser.add_argument("--root", help="document root to serve (default: a demo copy of www/ with edge-case files)")
    parser.add_argument("--binary", help="webshell binary to run (default: build webshell-release)")
    parser.add_argument("--strace", help="path to strace (default: from PATH)")
    parser.add_argument("server_args", nargs="*", help="extra webshell options after --, e.g. -- -c 8 -q 16")
    opts = parser.parse_args()

    def interrupt(signo, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    viz = Visualizer(opts)
    viz.start()
    ui = ThreadingHTTPServer(("127.0.0.1", opts.ui_port), make_handler(viz))
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    print(f"[viz] webshell is serving http://localhost:{opts.port}/ under strace")
    print(f"[viz] open the live view at  http://localhost:{opts.ui_port}/   (Ctrl+C to stop)")

    announced = False
    try:
        while True:
            time.sleep(0.5)
            if viz.server.poll() is not None and not announced:
                print("[viz] webshell exited; the page keeps showing the final state. Ctrl+C to quit.")
                announced = True
    except KeyboardInterrupt:
        pass
    finally:
        viz.stop()
        ui.shutdown()


if __name__ == "__main__":
    main()
