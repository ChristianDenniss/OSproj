"""Parses `strace -f -ttt -yy` output into structured system call records."""

import re

TRACED_SYSCALLS = (
    "accept", "accept4", "recvfrom", "read", "sendto", "write", "openat", "close",
    "fstat", "newfstatat", "pread64", "poll", "clone", "clone3", "execve", "wait4",
    "kill", "setpgid", "dup2", "fcntl", "setsockopt", "socket", "bind", "listen",
    "pipe2", "rt_sigprocmask", "rt_sigaction", "exit_group",
)
TRACED_SIGNALS = ("SIGINT", "SIGTERM", "SIGCHLD", "SIGPIPE")


def strace_command(strace, output_path, argv):
    return [
        strace, "-f", "-q", "-ttt", "-yy", "-s", "512",
        "-e", "trace=" + ",".join(TRACED_SYSCALLS),
        "-e", "signal=" + ",".join(TRACED_SIGNALS),
        "-o", output_path, "--",
    ] + list(argv)


LINE_RE = re.compile(r"^(\d+)\s+(\d+\.\d+)\s+(.*)$")
RESUMED_RE = re.compile(r"^<\.\.\. (\w+) resumed>(.*)$")
CALL_RE = re.compile(r"^(\w+)\((.*)$")
SIGNAL_RE = re.compile(r"^--- (\w+) (.*) ---$")
EXIT_RE = re.compile(r"^\+\+\+ (exited with (-?\d+)|killed by (\w+)).* \+\+\+$")
RESULT_RE = re.compile(r"^(-?\d+|0x[0-9a-f]+|\?)(<.*>)?(?:\s+(E[A-Z0-9_]+|ERESTART\w*)\s+\((.*)\))?(.*)$")
FD_RE = re.compile(r"^(-?\d+)(?:<(.*)>)?$")
TCP_RE = re.compile(r"TCP(?:v6)?:\[(.*)\]")


class Syscall:
    __slots__ = ("tid", "ts", "name", "args", "ret", "ret_deco", "err", "extra")

    def __init__(self, tid, ts, name, args, ret, ret_deco, err, extra):
        self.tid = tid
        self.ts = ts
        self.name = name
        self.args = args
        self.ret = ret
        self.ret_deco = ret_deco
        self.err = err
        self.extra = extra

    def fd(self, index=0):
        return parse_fd(self.args[index]) if index < len(self.args) else (None, None)

    def text(self, limit=160):
        joined = ", ".join(self.args)
        if len(joined) > limit:
            joined = joined[:limit] + "..."
        ret = "?" if self.ret is None else str(self.ret)
        if self.err:
            ret += " " + self.err
        return f"{self.name}({joined}) = {ret}"


class Signal:
    __slots__ = ("tid", "ts", "name", "info")

    def __init__(self, tid, ts, name, info):
        self.tid = tid
        self.ts = ts
        self.name = name
        self.info = info


class Exit:
    __slots__ = ("tid", "ts", "code", "signal")

    def __init__(self, tid, ts, code, signal):
        self.tid = tid
        self.ts = ts
        self.code = code
        self.signal = signal


def parse_fd(arg):
    """'7<TCP:[a->b]>' -> (7, 'TCP:[a->b]'); a plain number -> (n, None)."""
    m = FD_RE.match(arg.strip())
    if not m:
        return None, None
    return int(m.group(1)), m.group(2)


def tcp_peer(deco):
    """Returns 'ip:port' of the remote end from a TCP decoration, if present."""
    if not deco:
        return None
    m = TCP_RE.search(deco)
    if not m or "->" not in m.group(1):
        return None
    return m.group(1).split("->", 1)[1]


def split_args(text):
    """Splits a strace argument list at top-level commas."""
    args = []
    depth = 0
    current = []
    i = 0
    in_string = False
    while i < len(text):
        ch = text[i]
        if in_string:
            current.append(ch)
            if ch == "\\" and i + 1 < len(text):
                current.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            current.append(ch)
        elif ch in "([{<":
            depth += 1
            current.append(ch)
        elif ch == ">" and i > 0 and text[i - 1] in "-=":
            current.append(ch)
        elif ch in ")]}>":
            depth -= 1
            current.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        args.append(tail)
    return args


ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "v": "\v", "f": "\f", '"': '"', "\\": "\\"}


def decode_string(arg):
    """Decodes a strace quoted string into text. Returns (text, truncated)."""
    if not arg.startswith('"'):
        return "", False
    truncated = arg.endswith('"...')
    body = arg[1:-4] if truncated else arg[1:-1]
    out = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\" or i + 1 >= len(body):
            out.append(ch)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in ESCAPES:
            out.append(ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        elif nxt.isdigit():
            j = i + 1
            while j < len(body) and j < i + 4 and body[j] in "01234567":
                j += 1
            out.append(chr(int(body[i + 1:j], 8)))
            i = j
        else:
            out.append(nxt)
            i += 2
    return "".join(out), truncated


def split_call(rest):
    """'name(args) = result' -> (name, args_text, result_text)."""
    m = CALL_RE.match(rest)
    if not m:
        return None
    name, tail = m.group(1), m.group(2)
    cut = tail.rfind(") = ")
    if cut < 0:
        cut = tail.rfind(")")
        if cut < 0:
            return name, tail, ""
        return name, tail[:cut], tail[cut + 1:].lstrip(" =")
    return name, tail[:cut], tail[cut + 4:]


def parse_result(text):
    text = text.strip()
    m = RESULT_RE.match(text)
    if not m:
        return None, None, None, text
    raw, deco, err, _, extra = m.groups()
    if raw == "?":
        value = None
    elif raw.startswith("0x"):
        value = int(raw, 16)
    else:
        value = int(raw)
    if deco:
        deco = deco[1:-1]
    return value, deco, err, extra.strip()


class TraceParser:
    """Feeds raw lines; returns Syscall, Signal or Exit records, merging unfinished calls."""

    def __init__(self):
        self.pending = {}

    def feed(self, line):
        line = line.rstrip("\n")
        m = LINE_RE.match(line)
        if not m:
            return None
        tid = int(m.group(1))
        ts = float(m.group(2))
        rest = m.group(3)

        if rest.startswith("---"):
            sm = SIGNAL_RE.match(rest)
            return Signal(tid, ts, sm.group(1), sm.group(2)) if sm else None
        if rest.startswith("+++"):
            em = EXIT_RE.match(rest)
            if not em:
                return None
            code = int(em.group(2)) if em.group(2) is not None else None
            return Exit(tid, ts, code, em.group(3))

        if rest.endswith("<unfinished ...>"):
            self.pending[tid] = rest[: -len("<unfinished ...>")].rstrip()
            return None

        rm = RESUMED_RE.match(rest)
        if rm:
            head = self.pending.pop(tid, None)
            if head is None:
                return None
            rest = head + rm.group(2)

        parts = split_call(rest)
        if parts is None:
            return None
        name, args_text, result_text = parts
        value, deco, err, extra = parse_result(result_text)
        return Syscall(tid, ts, name, split_args(args_text), value, deco, err, extra)
