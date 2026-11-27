# CS 3404 Capstone: webshell

Christian Dennis (3729509)
University of New Brunswick Saint John, Fall 2026
Track B (webshell)

## 1. Purpose

`webshell` is an unprivileged HTTP/1.1 static file server built in strict C11.
It extends Lab 07 with a single-threaded `poll(2)` event loop, a background
filesystem worker, a fixed 4 KiB page cache, a local administrative console,
bounded access logging, and graceful shutdown. The goal is a correct systems
artifact under AddressSanitizer and UndefinedBehaviorSanitizer, not a
production web stack.

## 2. Module ownership

| Module | Responsibility |
| --- | --- |
| `main.c` | CLI, signal self-pipe, lifecycle |
| `http_server.c` | Listener/clients, poll loop, response driving |
| `http.c` | Parser, percent-decoding, `openat` path walk, MIME, headers |
| `cache.c` | Aligned 4096-byte frames, LRU, hit/miss counters |
| `io_worker.c` | One worker thread; open/read/log jobs via mutexed rings |
| `logger.c` | Bounded ring of access-log records |
| `shell.c` | STDIN admin commands and async `fork`/`exec` children |

The event-loop thread alone owns sockets, `client_conn_t` state, cache
metadata, and counters. The worker never touches live sockets. Diagnostic
children are process groups reaped with non-blocking `waitpid`.

## 3. Connection state machine

```
READING_REQ -> WAIT_FILE -> SENDING_HEADERS -> (WAIT_PAGE <-> SENDING_BODY) -> READING_REQ
```

`WAIT_FILE` / `WAIT_PAGE` wait on worker completions; a cache hit skips the
wait. HEAD omits the body stages. Errors send a bounded response then close
when keep-alive is inappropriate. Each client tracks a generation so a stale
worker completion cannot mutate a reused slot. `POLLOUT` is requested only
when bytes are pending; waiting for disk is not writable work. Partial
`send` progress is retained in `hdr_sent` / `stage_sent`, and each
`EAGAIN`/`EWOULDBLOCK` increments `send_would_block`.

Server lifecycle is `RUNNING -> DRAINING -> EXIT`. Shutdown closes the
listener and idle clients, marks in-flight responses `Connection: close`,
drains until idle or a deadline, flushes logs, terminates children
(SIGTERM then SIGKILL), joins the worker, and frees heap resources.

## 4. Signals and invariants

SIGINT/SIGTERM only set a `sig_atomic_t` and write one byte to a self-pipe
polled by the loop; cleanup never runs in a handler. SIGPIPE is ignored at
the process level; sends use `MSG_NOSIGNAL`.

Invariants held by construction and tested under load: every active socket is
non-blocking with one owner; FDs are close-on-exec; path resolution walks
components with `openat(..., O_NOFOLLOW)` under a held document-root FD and
rejects symlinks/special files; cache frames are page-aligned and never
referenced across eviction (responses copy into a per-client staging page);
log ring capacity is never exceeded (admission waits for a reservation);
children are bounded and reaped; ASan/UBSan runs exit cleanly.

## 5. Build, run, and admin

```
make                 # ./webshell with required -fsanitize=address,undefined
make release         # ./webshell-release (-O2, no sanitizers) for benchmarks
make test            # cache unit test + Python suite
./webshell [-p port] [-r docroot] [-l access.log] [-c frames] [-j jobs] [-L logcap]
```

Defaults: port 8080, `./www`, 64 cache frames. Admin STDIN commands:
`status`, `cache stats`, `cache flush`, `exec <cmd>`, `shutdown`, `help`.

## 6. Verification (recorded on Ubuntu WSL2)

Strict build (zero warnings):

```
$ make clean && make
gcc ... -std=c11 -Wall -Wextra -Werror -pedantic -g -fsanitize=address,undefined -pthread ...
```

Automated suite (61 tests, ASan/UBSan process exit 0):

```
$ make test
cache_test: all checks passed
...
Ran 61 tests in 19.510s
OK
```

Coverage includes fragmented/pipelined HTTP, MIME types, HEAD, traversal
(direct, percent-encoded, symlink), FIFO rejection, LRU under a 2-frame
cache, worker job-pool saturation, admin commands under concurrent load,
async `exec`, descriptor hygiene via `/proc/<pid>/fd`, access-log format and
ring wraparound, and graceful drain vs deadline abort.

Partial-write instrumentation (`tests/slow_client_demo.py`): an 8 MiB
response with a 2 KiB client receive buffer and slow drain forces non-blocking
`send` to return `EAGAIN`:

```
[demo] before: send_would_block=0
[demo] mid-transfer (262144 B): send_would_block=1
[demo] after: send_would_block=1 received=8388608/8388608
[demo] [webshell] Stopped. ... send_would_block=1
[demo] OK: non-blocking send returned EAGAIN under a slow reader
```

Load sample (sanitizer build, keep-alive):

```
$ ab -n 2000 -c 50 -k http://127.0.0.1:18080/index.html
Complete requests:      2000
Failed requests:        0
Requests per second:    42896.36 [#/sec] (mean)
```

No throughput target is claimed by the specification; the figure only shows
that concurrent keep-alive traffic completed without failed requests under
the required sanitizer build.
