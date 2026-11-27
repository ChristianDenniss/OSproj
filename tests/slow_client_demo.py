#!/usr/bin/env python3
"""Demonstrate that non-blocking sends hit EAGAIN under a slow reader.

Creates a multi-megabyte fixture, opens a client with a tiny receive buffer,
drains the response slowly, and prints the admin `send_would_block` counter
before and after. Exit status is 0 only when the counter increases.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from webshell_harness import Conn, ServerProcess, request  # noqa: E402

SIZE = 8 * 1024 * 1024
RCVBUF = 2048
CHUNK = 256


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="webshell-slow-")
    project_www = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "www")
    www = os.path.join(tmp, "www")
    shutil.copytree(project_www, www)
    blob = os.urandom(SIZE)
    with open(os.path.join(www, "big.bin"), "wb") as f:
        f.write(blob)

    server = ServerProcess(www, tmp)
    try:
        server.start()
        before = server.command("status", r"send_would_block=(\d+)")
        before_n = int(before.group(1))
        print(f"[demo] before: send_would_block={before_n}")

        conn = Conn(server.port, timeout=60, rcvbuf=RCVBUF)
        # Also clamp the kernel receive buffer after connect; some stacks ignore
        # the pre-connect setsockopt until the handshake completes.
        conn.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)
        conn.send(request("GET", "/big.bin"))

        # Read headers, then drain the body slowly so the server send buffer fills.
        while b"\r\n\r\n" not in conn.buf:
            conn._fill()
        header, conn.buf = conn.buf.split(b"\r\n\r\n", 1)
        print(f"[demo] response head:\n{header.decode('latin-1', errors='replace').splitlines()[0]}")

        received = len(conn.buf)
        conn.buf = b""
        deadline = time.monotonic() + 25
        while received < SIZE and time.monotonic() < deadline:
            try:
                conn.sock.settimeout(0.5)
                chunk = conn.sock.recv(CHUNK)
            except socket.timeout:
                chunk = b""
            if chunk:
                received += len(chunk)
            # Pause often enough that the peer TCP window stays pressured.
            time.sleep(0.02)

            if received >= 64 * 1024 and received % (256 * 1024) < CHUNK:
                mid = server.command("status", r"send_would_block=(\d+)", timeout=2.0)
                mid_n = int(mid.group(1))
                print(f"[demo] mid-transfer ({received} B): send_would_block={mid_n}")
                if mid_n > before_n:
                    # Finish draining quickly once we have evidence.
                    conn.sock.settimeout(10)
                    while received < SIZE:
                        more = conn.sock.recv(65536)
                        if not more:
                            break
                        received += len(more)
                    break

        after = server.command("status", r"send_would_block=(\d+)")
        after_n = int(after.group(1))
        print(f"[demo] after: send_would_block={after_n} received={received}/{SIZE}")
        conn.close()

        server.write_raw(b"shutdown\n")
        code = server.wait(15)
        print(f"[demo] server exit={code}")
        stop_line = [ln for ln in server.stdout.splitlines() if "send_would_block=" in ln and "Stopped" in ln]
        if stop_line:
            print(f"[demo] {stop_line[-1]}")

        if after_n <= before_n:
            print("[demo] FAIL: send_would_block did not increase (partial-write not observed)")
            return 1
        if received != SIZE:
            print(f"[demo] FAIL: incomplete body ({received}/{SIZE})")
            return 1
        print("[demo] OK: non-blocking send returned EAGAIN under a slow reader")
        return 0
    finally:
        if server.proc is not None and server.proc.poll() is None:
            server.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
