# Webshell request and control flow

This document explains how work moves through `webshell`: one HTTP GET/HEAD,
the admin console, logging, and shutdown. It is a companion to `README.md`
(the official design report) and is meant for reading the code in order.

## 1. Processes and threads

```
  ┌─────────────────────────────────────────────────────────────┐
  │  webshell process                                           │
  │                                                             │
  │   event-loop thread              I/O worker thread          │
  │   ─────────────────              ────────────────           │
  │   poll(2)                        waits on job queue         │
  │   accept / recv / send           openat / pread             │
  │   HTTP state machine             batch-write access.log     │
  │   cache metadata                 signals notify pipe        │
  │   admin STDIN                                           │
  │   child reaping                                         │
  │                                                             │
  │   diagnostic children (from `exec <cmd>`)                   │
  │   ─ separate process groups, reaped with waitpid(WNOHANG)   │
  └─────────────────────────────────────────────────────────────┘
```

Ownership rules:

- Only the event-loop thread touches client sockets, `client_conn_t`, cache
  metadata, and server counters.
- The worker never writes to a live socket.
- Queue mutexes protect only the rings, never disk or network I/O.

## 2. What `poll` watches

Each loop iteration rebuilds a descriptor set that can include:

| FD | When | Meaning |
| --- | --- | --- |
| listening socket | not draining | new clients |
| each client socket | always (while open) | `POLLIN` while reading a request; `POLLOUT` only when bytes are pending |
| worker notify pipe | always | a job finished |
| STDIN | while admin input is open | a command line (or partial line) arrived |
| signal self-pipe | always | SIGINT/SIGTERM was recorded |

`POLLOUT` is not armed while a connection is waiting on disk. Waiting for a
file is not “writable work.”

## 3. Connection state machine

```
 READING_REQ
      │  complete headers parsed
      ▼
 WAIT_FILE ──────── worker opens/stats the path ────────┐
      │                                                 │
      ▼                                                 │
 SENDING_HEADERS ◄──────────────────────────────────────┘
      │  headers fully sent
      ├─────────────── HEAD or empty body ──► finish → READING_REQ or close
      ▼
 WAIT_PAGE ◄──────────────────────────────────┐
      │  cache hit, or worker page read done  │
      ▼                                       │
 SENDING_BODY ── more pages remain ───────────┘
      │  body fully sent
      ▼
 finish_transaction → READING_REQ (keep-alive) or close
```

Errors jump to a bounded error response (still via `SENDING_HEADERS` /
optional body), then usually close.

## 4. One GET, step by step

Example: `GET /index.html HTTP/1.1` with `Host` and default keep-alive.

### 4.1 Accept

1. Listener becomes readable.
2. `accept` yields a new FD; set `O_NONBLOCK` and close-on-exec.
3. Store the client in a free slot (`MAX_CLIENTS`), bump `generation`,
   record peer IP, state = `READING_REQ`.

### 4.2 Read and parse (`READING_REQ`)

1. `recv` appends into `rx_buf` (may take several readable events).
2. `http_parse_request` looks for `\r\n\r\n`.
   - incomplete → return to `poll`
   - malformed / unsupported → prepare an error response
   - complete → continue
3. Reserve one access-log ring slot (`logger_reserve`).
   - if the ring is full → mark `waiting_for_log` and defer (backpressure);
     do not block the loop and do not silently drop the log.

### 4.3 Resolve the file (`WAIT_FILE`)

1. Decode the target (`http_decode_path`): strip query, percent-decode once,
   reject `..`, bad escapes, and overlong paths. `/` becomes `/index.html`.
2. Submit an open job to the worker with `(client slot, generation)`.
3. Worker walks the path under the document-root directory FD with
   `openat(..., O_NOFOLLOW)`, rejects symlinks and non-regular files, `fstat`s.
4. On completion, the event loop checks the generation still matches, then
   builds response headers (status, MIME, `Content-Length`, `Connection`).

### 4.4 Send headers (`SENDING_HEADERS`)

1. `send` may accept only part of `hdr_buf`.
2. Remember `hdr_sent`; on `EAGAIN` increment `send_would_block` and wait for
   `POLLOUT`.
3. When headers are done:
   - HEAD or zero-length body → `finish_transaction`
   - otherwise → `WAIT_PAGE` (or `SENDING_BODY` if a page is already staged)

### 4.5 Body pages (`WAIT_PAGE` / `SENDING_BODY`)

Files are streamed in 4096-byte pages, not loaded whole.

For each page index:

1. `cache_lookup(file_id, page_index)`
   - **hit** → copy into the per-client `stage[]` buffer
   - **miss** → worker `pread`s that page; on completion, `cache_insert`, copy
     to `stage[]`
2. `SENDING_BODY` sends `stage` with the same partial-write logic as headers.
3. After a full page send, if more body remains → back to `WAIT_PAGE`.

Why copy into `stage`? Cache flush/eviction can invalidate a frame while a
slow client is still draining. The staging page is owned by the connection.

`file_id` is device + inode + size + mtime (nanoseconds when available), so a
replaced file does not reuse stale pages under normal static-file assumptions.

### 4.6 Finish

1. Increment `requests_served`.
2. Append the reserved log record:
   `[Timestamp] ClientIP "METHOD /path" Status Bytes`
3. If keep-alive: `memmove` any leftover pipelined bytes in `rx_buf`, reset
   response fields, return to `READING_REQ`.
4. Else: close the client (one close path; clear slot).

## 5. HEAD, pipelining, and partial I/O

- **HEAD** uses the same open/header path; `send_body` is false, so the body
  stages are skipped. `Content-Length` still reflects the real size.
- **Pipelining**: after one response, unconsumed request bytes stay in
  `rx_buf` and are parsed next. Fairness caps limit how many transactions or
  pages one connection may drive before yielding to others.
- **Partial writes**: every successful `send` advances an offset; `EAGAIN` is
  expected under a slow reader and is counted in `send_would_block`
  (`make demo-slow`).

## 6. Cache and worker interaction

```
 event loop                         worker
 ─────────                          ──────
 cache_lookup hit? ──yes──► stage + send
        │ no
        ▼
 submit READ job ──────────────► pread(page)
        │                         │
        │◄──── completion + data ─┘
 cache_insert
 copy to stage
 send
```

Open jobs and log-flush jobs use the same rings. If the job pool is full, the
connection stays in `WAIT_FILE` / `WAIT_PAGE` and retries when capacity frees
(`io_deferred` counts those deferrals).

## 7. Admin console flow

STDIN is registered in the same `poll` set as the sockets.

```
 readable STDIN → append to line buffer
               → on '\n', dispatch exact command:

 status        → print uptime, clients, requests, bytes, extras
 cache stats   → hits/misses/ratio/frames used
 cache flush   → invalidate frames, bump epoch
 exec <cmd>    → fork + execve("/bin/sh", "-c", cmd) asynchronously
 shutdown      → begin drain (see below)
```

`exec` details:

1. Bound concurrent children (`MAX_CHILDREN`).
2. Child: `setpgid`, redirect stdin from `/dev/null`, then `execve`.
3. Parent tracks PID; event loop reaps with `waitpid(-1, ..., WNOHANG)`.
4. Never `wait()` in the network path for a long command.

## 8. Access log flow

```
 admit request ──► reserve ring slot
 finish / abort ──► fill record (or release reservation)
 periodic timer / high water ──► worker LOG job writes a batch to access.log
 shutdown ──► flush remaining records before joining the worker
```

The event loop never does a blocking `write` of the log file itself.

## 9. Shutdown flow

```
 shutdown command or SIGINT/SIGTERM
        │
        ▼
 RUNNING → DRAINING
   • close listener (no new accepts)
   • close idle keep-alive clients
   • mark active responses Connection: close
   • stop admitting new requests
        │
        ▼
 drain until no clients, or drain deadline
        │
        ▼
 server_close:
   terminate children (SIGTERM, then SIGKILL after grace)
   flush logs / stop worker / join thread
   destroy cache, close root/log FDs, free heap
   exit (ASan/UBSan clean)
```

Signal handlers only set a `sig_atomic_t` and write one byte to the self-pipe.
All real cleanup runs on the event-loop thread.

## 10. Where to read in the source

| Concern | Primary files |
| --- | --- |
| `poll` loop, accept, drive, shutdown | `src/http_server.c` |
| Parse, path decode, `openat` walk, MIME, headers | `src/http.c` |
| LRU frames | `src/cache.c` |
| Job rings + worker thread | `src/io_worker.c` |
| Log ring | `src/logger.c` |
| Admin commands + children | `src/shell.c` |
| CLI, signal self-pipe | `src/main.c` |

## 11. How to observe the flow

```bash
make
./webshell                 # admin on this terminal
# elsewhere:
curl -i http://127.0.0.1:8080/
make test                  # automated path coverage
make demo-slow             # forces send_would_block
bash tests/load_check.sh   # ab under load + live admin commands
```
