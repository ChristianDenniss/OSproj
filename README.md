# CS 3404 Capstone: webshell

Christian Dennis (3729509)
University of New Brunswick Saint John, Fall 2026
Track B (webshell)

## Purpose

`webshell` is an unprivileged HTTP/1.1 static file server in strict C11. It
extends Lab 07 with a single-threaded `poll(2)` event loop (one thread owns
the sockets; a second worker thread handles disk), a fixed 4 KiB page cache
(4096-byte frames), a local admin console, a bounded access-log ring, and
graceful shutdown. Correctness under AddressSanitizer and
UndefinedBehaviorSanitizer is required; production features are not.

## Architecture

| Module | Responsibility |
| --- | --- |
| `main.c` | CLI, signal self-pipe, lifecycle |
| `http_server.c` | Listener/clients, poll loop, response driving |
| `http.c` | Parser, path decoding, `openat` walk, MIME, headers |
| `cache.c` | Page-aligned 4096-byte frames (one 4 KiB page each), LRU, hit/miss |
| `io_worker.c` | Worker thread; open/read/log jobs on bounded rings |
| `logger.c` | Bounded access-log ring and formatting |
| `shell.c` | STDIN admin commands and async diagnostic children |

Only the event-loop thread owns sockets, `client_conn_t` state, cache metadata,
and counters. The worker never touches live sockets. Children are process
groups reaped with non-blocking `waitpid`.

Connection states:

```
READING_REQ -> WAIT_FILE -> SENDING_HEADERS -> (WAIT_PAGE <-> SENDING_BODY) -> READING_REQ
```

Cache hits skip waits; HEAD skips body stages. Each client carries a generation
so stale worker completions cannot mutate a reused slot. `POLLOUT` is armed only
when bytes are pending. Partial sends keep `hdr_sent` / `stage_sent`; each
`EAGAIN` increments `send_would_block`. Cache keys use device, inode, size, and
mtime (including nanoseconds where available); the design assumes static files
and does not claim a snapshot under concurrent mutation. Responses copy pages
into a per-client staging buffer so eviction or `cache flush` cannot corrupt an
in-flight send.

Server lifecycle: `RUNNING -> DRAINING -> EXIT`. Shutdown closes the listener
and idle clients, finishes active responses with `Connection: close` (or aborts
at the drain deadline), flushes logs, SIGTERM/SIGKILL children, joins the
worker, and frees heap resources.

## Signals and invariants

SIGINT/SIGTERM only bump a `sig_atomic_t` and write a self-pipe byte; cleanup
never runs in a handler. SIGPIPE is ignored; sends use `MSG_NOSIGNAL`.

Held invariants: non-blocking sockets with one owner; close-on-exec FDs; path
walks with `openat(..., O_NOFOLLOW)` under a held document-root FD (symlinks and
special files rejected); page-aligned cache frames; log-ring capacity never
exceeded; bounded reaped children; clean ASan/UBSan exit.

## Build and admin

```
make              # ./webshell (-fsanitize=address,undefined)
make release      # ./webshell-release (-O2, no sanitizers)
make test         # cache unit test + Python suite
make demo-slow    # prove send_would_block under a slow reader
make package      # build cs3404_capstone_3729509.tar.gz
./webshell [-p port] [-r docroot] [-l access.log] [-c frames] [-j jobs] [-L logcap]
```

Defaults: port 8080 (unprivileged), `./www`, 64 frames (256 KiB of
cached payload at 4096 bytes per page). Admin commands: `status`,
`cache stats`, `cache flush`, `exec <cmd>`, `shutdown`, `help`.

## Verification (Ubuntu WSL2)

```
$ make clean && make
# zero warnings under -std=c11 -Wall -Wextra -Werror -pedantic -g
# -fsanitize=address,undefined -pthread

$ make test
cache_test: all checks passed
Ran 61 tests in 19.638s
OK
```

Suite coverage: fragmented and pipelined HTTP, MIME, HEAD, traversal (direct,
encoded, symlink), FIFO rejection, LRU under a 2-frame cache, worker saturation,
admin under load, async `exec`, `/proc` FD hygiene, log wraparound, drain vs
deadline abort.

Partial-write evidence (`make demo-slow`; 8 MiB body, tiny client receive buffer):

```
[demo] before: send_would_block=0
[demo] mid-transfer (262144 B): send_would_block=1   # 256 KiB received so far
[demo] after: send_would_block=1 received=8388608/8388608  # full 8 MiB
[demo] OK: non-blocking send returned EAGAIN under a slow reader
```

Concurrent load under the sanitizer build (no throughput target claimed;
10000 requests at concurrency 50):

```
$ ab -n 10000 -c 50 http://127.0.0.1:18080/index.html
Complete requests:      10000
Failed requests:        0

$ ab -k -n 10000 -c 50 http://127.0.0.1:18080/index.html
Complete requests:      10000
Failed requests:        0
Keep-Alive requests:    10000

[webshell] Stopped. requests=20000 ... log_written=20000 log_lost=0
# sanitizer stderr empty; process exit 0
```
