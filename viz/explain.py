"""Plain-language reasons behind the flags, states and decisions the server makes."""

import os
import pwd
import grp
import signal
import stat

FLAG_WHY = {
    "O_RDONLY": "Opened read-only. The server never modifies what it serves, so it asks for no more access than it needs.",
    "O_WRONLY": "Write-only: this end is only ever written to.",
    "O_RDWR": "Sockets are bidirectional: the server reads requests and writes responses on the same descriptor.",
    "O_NONBLOCK": "Nonblocking: a read or write that cannot finish right now returns EAGAIN instead of putting the whole event loop to sleep. This is what lets one thread serve many clients.",
    "O_CLOEXEC": "Close-on-exec: the descriptor is closed automatically when a diagnostic `exec` child replaces itself with /bin/sh, so children can never hold client sockets, the log, or the listener open.",
    "FD_CLOEXEC": "Close-on-exec, set after creation with fcntl(F_SETFD). Children started by `exec` do not inherit this descriptor.",
    "O_NOFOLLOW": "Refuses to follow a symbolic link at this path component (open fails with ELOOP). A symlink inside www/ could otherwise point anywhere on the disk, so the server answers 403 instead.",
    "O_DIRECTORY": "This intermediate path component must be a real directory. Combined with O_NOFOLLOW, the path is walked one verified directory at a time, starting from the document root descriptor, so `..` tricks and links cannot escape it.",
    "O_CREAT": "Create the access log if it does not exist yet.",
    "O_APPEND": "Every write lands at the current end of the file, atomically positioned by the kernel, so log lines are never interleaved or overwritten.",
    "O_LARGEFILE": "Offsets are 64-bit (set automatically on 64-bit Linux).",
    "TCP_NODELAY": "Disables Nagle's algorithm. Headers and body pages go out as separate send() calls; without this, the second small segment waits for the client's delayed ACK, about 40 ms per keep-alive request.",
    "SO_REUSEADDR": "Lets the server bind its port again immediately after a restart instead of waiting out old connections in TIME_WAIT.",
    "MSG_NOSIGNAL": "If the client has already disconnected, send() returns EPIPE instead of raising SIGPIPE, which would otherwise kill the server.",
    "0644": "Log file mode rw-r--r--: the owner can write, everyone else can only read.",
}

STATE_WHY = {
    "READING_REQ": "Waiting for request bytes. The socket is in the poll set with POLLIN, so the loop only touches it when the kernel reports data (or a disconnect).",
    "WAIT_FILE": "The request was parsed and handed to the I/O worker thread, which is opening the file. Poll interest is 0, so the loop ignores this socket until the worker writes a wakeup byte to the notify pipe.",
    "SENDING_HEADERS": "The response header is queued. send() is nonblocking; anything the kernel cannot take right now is kept and the socket gets POLLOUT interest.",
    "WAIT_PAGE": "The next 4 KB page was not in the page cache, so the worker is reading it with pread(). Poll interest is 0 until the page arrives.",
    "SENDING_BODY": "A 4 KB page is being sent. If send() accepts only part of it (a partial write) or returns EAGAIN, the rest waits for POLLOUT.",
    "CLOSED": "The descriptor has been closed and its slot is free.",
}

POLL_WHY = {
    "POLLIN": "Wake me when there is something to read (request bytes, a new connection, a wakeup byte, admin input).",
    "POLLOUT": "Wake me when the kernel send buffer has room again.",
    "0": "Registered but not interested in anything: the connection is waiting on the worker thread, not on the network.",
}

STATUS_WHY = {
    200: "The file was opened through the safe path walk, is a regular file, and was streamed page by page.",
    400: "The request was malformed.",
    403: "The request was understood but refused.",
    404: "No such file under the document root (open returned ENOENT or ENOTDIR).",
    405: "Only GET and HEAD are supported; the response carries `Allow: GET, HEAD` and closes the connection so an unread body cannot be mistaken for the next request.",
    413: "The request declared a body (Content-Length > 0); request bodies are not accepted.",
    414: "The target path is too long for the server's fixed buffers.",
    431: "The request headers did not fit in the 8 KB request buffer.",
    500: "An unexpected error while opening the file.",
    501: "The method name is too long or Transfer-Encoding was used; neither is implemented.",
    503: "The server ran out of file descriptors while opening the file.",
    505: "Only HTTP/1.x is supported.",
}

SIGNAL_WHY = {
    "SIGPIPE": "Ignored (SIG_IGN). Writing to a socket the client already closed must not terminate the server; send() uses MSG_NOSIGNAL too.",
    "SIGINT": "Caught by a handler that only increments a counter and writes one byte to the signal self-pipe. The event loop sees the byte and begins a graceful shutdown.",
    "SIGTERM": "Same as SIGINT: graceful drain-then-close shutdown via the self-pipe. A second signal skips the drain.",
    "SIGCHLD": "Caught (SA_NOCLDSTOP) so the loop wakes when an `exec` child exits; it then reaps with waitpid(-1, WNOHANG) so no zombies remain.",
    "SIGHUP": "Blocked in the worker thread.",
    "SIGQUIT": "Blocked in the worker thread.",
}


def hex_dot_segment(path):
    for segment in path.split("/"):
        if segment in (".", ".."):
            return segment
    return None


def decode_target(target):
    """Mirrors http_decode_path: returns (status, decoded_path_or_reason)."""
    out = []
    i = 0
    while i < len(target) and target[i] != "?":
        ch = target[i]
        if ch == "#":
            return 400, "a raw '#' fragment marker in the target"
        if ch == "%":
            pair = target[i + 1:i + 3]
            try:
                value = int(pair, 16) if len(pair) == 2 else None
            except ValueError:
                value = None
            if value is None:
                return 400, f"a malformed percent escape near '{target[i:i + 3]}'"
            if value == ord("/"):
                return 400, "an encoded slash (%2F), which would make the path segments ambiguous"
            ch = chr(value)
            i += 2
        if ord(ch) < 0x20 or ord(ch) == 0x7F or ch == "\\":
            return 400, "a control character or backslash in the decoded path"
        out.append(ch)
        i += 1
    path = "".join(out)
    if not path.startswith("/"):
        return 400, "the decoded path does not start with '/'"
    dot = hex_dot_segment(path)
    if dot is not None:
        return 403, f"a '{dot}' path segment after percent-decoding (so %2e%2e is caught too). Dot segments are rejected before any file is touched."
    if path.endswith("/"):
        path += "index.html"
    return 0, path


def explain_status(txn):
    """Builds the 'why this status' text for a finished or in-progress transaction."""
    status = txn.get("status")
    if status is None:
        return "No response yet."
    method = txn.get("method") or "?"
    reason = STATUS_WHY.get(status, "")
    chain = txn.get("open_chain") or []
    failed = next((step for step in chain if step.get("err")), None)
    mode = txn.get("file_mode")

    if status == 403:
        if failed and failed["err"] == "ELOOP":
            return f"403: '{failed['segment']}' is a symbolic link. The worker opened it with O_NOFOLLOW, the kernel returned ELOOP, and the server refused rather than follow a link that could lead outside www/."
        if failed and failed["err"] in ("EACCES", "EPERM"):
            return f"403: the kernel denied read access to '{failed['segment']}' ({failed['err']}). The server user lacks permission for it."
        if mode and not mode.startswith("S_IFREG"):
            kind = mode.split("|")[0]
            return f"403: the path exists but is not a regular file ({kind}). The worker checks S_ISREG after fstat and closes anything else; it opened with O_NONBLOCK so a FIFO could not stall it."
        code, why = decode_target(txn.get("target") or "")
        if code == 403:
            return "403: the target contains " + why
    if status == 400:
        code, why = decode_target(txn.get("target") or "")
        if code == 400:
            return "400: the target contains " + why + "."
        return "400: the request line or headers were malformed (for example a missing Host header on HTTP/1.1, or a bad header line)."
    if status == 404 and failed:
        if failed["err"] == "ENOTDIR" and failed.get("kind") == "directory":
            return (f"404: '{failed['segment']}' was needed as a directory but is not a real one. It exists, but it is a "
                    "file or a symbolic link, and openat with O_DIRECTORY|O_NOFOLLOW refuses both with ENOTDIR, so the "
                    "path walk cannot be redirected through a link.")
        return f"404: open of '{failed['segment']}' returned {failed['err']}."
    if status == 405:
        return f"405: method '{method}' is not GET or HEAD. " + reason
    if status == 200 and method == "HEAD":
        return "200 (HEAD): same headers as GET, including Content-Length, but no body is sent and the cache is not consulted."
    return f"{status}: {reason}" if reason else str(status)


FILE_FLAG_WHY = {
    "O_NONBLOCK": "On a file open, nonblocking keeps a FIFO planted in www/ from stalling the worker: opening a FIFO for reading normally waits until some process opens the other end.",
}


def decode_open_flags(text, file_open=False):
    """'O_RDONLY|O_NONBLOCK' -> list of (flag, why)."""
    rows = []
    for flag in text.split("|"):
        flag = flag.strip()
        if flag:
            why = FILE_FLAG_WHY.get(flag) if file_open else None
            rows.append((flag, why or FLAG_WHY.get(flag, "")))
    return rows


FDINFO_FLAGS = [
    (0o100, "O_CREAT"),
    (0o2000, "O_APPEND"),
    (0o4000, "O_NONBLOCK"),
    (0o100000, "O_LARGEFILE"),
    (0o200000, "O_DIRECTORY"),
    (0o400000, "O_NOFOLLOW"),
    (0o2000000, "O_CLOEXEC"),
]


def decode_fdinfo_flags(octal_text):
    value = int(octal_text, 8)
    names = [("O_RDONLY", "O_WRONLY", "O_RDWR", "O_ACCMODE?")[value & 3]]
    for bit, name in FDINFO_FLAGS:
        if value & bit:
            names.append(name)
    return names


def read_fdinfo(pid, fd):
    """Live flags for an open descriptor, from /proc. Returns None if it is closed."""
    try:
        with open(f"/proc/{pid}/fdinfo/{fd}") as f:
            info = dict(line.split(":", 1) for line in f.read().splitlines() if ":" in line)
        target = os.readlink(f"/proc/{pid}/fd/{fd}")
    except OSError:
        return None
    flags = info.get("flags", "0").strip()
    return {"target": target, "flags_octal": flags, "flags": decode_fdinfo_flags(flags), "pos": info.get("pos", "").strip()}


def signal_names(hex_mask):
    value = int(hex_mask, 16)
    names = []
    for n in range(1, 65):
        if value & (1 << (n - 1)):
            try:
                names.append(signal.Signals(n).name)
            except ValueError:
                names.append(f"SIG{n}")
    return names


def read_task_status(pid, tid=None):
    path = f"/proc/{pid}/task/{tid}/status" if tid else f"/proc/{pid}/status"
    try:
        with open(path) as f:
            return dict((k.strip(), v.strip()) for k, v in (line.split(":", 1) for line in f if ":" in line))
    except OSError:
        return None


def user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def group_name(gid):
    try:
        return grp.getgrgid(gid).gr_name
    except KeyError:
        return str(gid)


def server_can_read(st, uid, gids):
    if uid == 0:
        return True, "the server runs as root"
    if st.st_uid == uid:
        return bool(st.st_mode & stat.S_IRUSR), "owner bits apply (the server user owns the file)"
    if st.st_gid in gids:
        return bool(st.st_mode & stat.S_IRGRP), "group bits apply (the server is in the file's group)"
    return bool(st.st_mode & stat.S_IROTH), "'other' bits apply"


def file_verdict(root, rel, uid, gids):
    """Predicts how the server would answer GET for a file under the root, and why."""
    path = os.path.join(root, rel)
    parts = rel.split("/")
    walked = root
    for i, part in enumerate(parts):
        walked = os.path.join(walked, part)
        try:
            lst = os.lstat(walked)
        except OSError as exc:
            return 404, f"lstat failed: {exc.strerror}"
        if stat.S_ISLNK(lst.st_mode):
            target = os.readlink(walked)
            if i < len(parts) - 1:
                return 404, (f"'{part}' is a symlink to {target!r}, used here as a directory; "
                             "O_DIRECTORY|O_NOFOLLOW makes openat fail with ENOTDIR")
            return 403, (f"symlink to {target!r}; O_NOFOLLOW makes openat fail with ELOOP. "
                         f"Used as a directory (/{rel}/...) it gives 404 instead: O_DIRECTORY|O_NOFOLLOW fails with ENOTDIR")
        if i < len(parts) - 1 and not stat.S_ISDIR(lst.st_mode):
            return 404, f"'{part}' is not a directory (ENOTDIR)"
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        return 403, f"not a regular file ({stat.filemode(st.st_mode)[0]} type); S_ISREG check after fstat refuses it"
    ok, which = server_can_read(st, uid, gids)
    if not ok:
        return 403, f"not readable by the server user: {which}, and they lack r (EACCES)"
    return 200, f"regular file, readable because {which}"
