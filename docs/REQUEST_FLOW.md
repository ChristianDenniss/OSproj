# How webshell actually works

Human explanations + the real technical path. Same server as `README.md`.

One-liner:

> **webshell is basically a tiny nginx we built by hand** — one polite waiter
> taking orders from every table at once (`poll` event loop), plus one kitchen
> guy who only does the slow disk work (I/O worker thread).


## 1. Processes, threads, ownership

Theres **one process**, two main roles inside it:

| Role | Thread | Owns | Must not do |
| --- | --- | --- | --- |
| Event loop | main | sockets, `client_conn_t`, cache metadata, counters, admin STDIN, child reaping | block on regular-file disk I/O |
| I/O worker | `pthread` | open/stat/`pread`, batch `access.log` writes | touch live client sockets |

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
  │   admin STDIN / waitpid(WNOHANG)                            │
  │                                                             │
  │   diagnostic children (`exec <cmd>`): own process groups    │
  └─────────────────────────────────────────────────────────────┘
```

Queue mutexes protect **only** the job/completion rings — never disk or
network I/O across a lock.

Sticky line:

> **`poll` is the waiter’s headset.** It does not cook. It just says
> “table 3’s ready / kitchen dinged / boss typed something.”


## 2. Why this shape (not thread-per-client, not sync disk in the loop)

**Not one thread per client.** Spec wants `poll` multiplexing. Thread-per-client
hides the concurrency model and makes shared cache/counters  messier.

> **Thread-per-client is hiring a personal waiter per table.**
> **`poll` is one waiter with a checklist of every table.**

**Why a worker at all.** `O_NONBLOCK` on a socket means network ops can return
`EAGAIN`. A regular-file `read`/`open` can still block. If the event loop did
that inline, one slow disk op stalls every client,.

> **Nonblocking sockets are “I’ll text you back.”**
> **Disk reads are still “standing at the counter.”**
> **The worker is who we send to the counter so the waiter doesn’t freeze.**

Code: `src/http_server.c` (loop), `src/io_worker.c` (worker + rings + notify pipe).


## 3. What `poll` watches

Each loop itteration rebuilds the FD set (`server_run_event_loop`):

| FD | When armed | Meaning |
| --- | --- | --- |
| listening socket | not draining | `accept` new clients |
| each client socket | while open | `POLLIN` in `READING_REQ`; `POLLOUT` only when bytes are pending (`SENDING_HEADERS` / `SENDING_BODY`) |
| worker notify pipe | always | completions ready (`io_worker_take_completions`) |
| `STDIN_FILENO` | while admin input open | admin line data (`shell_on_readable`) |
| signal self-pipe | always | SIGINT/SIGTERM recorded (`main.c`) |

`POLLOUT` is **not** requested while waiting on disk (`WAIT_FILE` / `WAIT_PAGE`).
Waiting for a file isnt writable work (`client_poll_events`).

> **We only ask “can I write?” when we actually have bytes in hand.**


## 4. Connection state machine

Per-client states in `http_server.h` / driven by `client_drive`:

```
 READING_REQ
      │  headers complete (or error response prepared)
      ▼
 WAIT_FILE ──── worker OPEN job ────┐
      │                             │
      ▼                             │
 SENDING_HEADERS ◄──────────────────┘
      │  headers fully sent
      ├──── HEAD / empty body ──► finish_transaction → READING_REQ or close
      ▼
 WAIT_PAGE ◄──────────────────────────────┐
      │  cache hit or worker READ done    │
      ▼                                   │
 SENDING_BODY ── more body remain ────────┘
      │  body complete
      ▼
 finish_transaction → READING_REQ (keep-alive) or close
```

Errors still go through a bounded header/body send path, then usually close.

Each client tracks: `fd`, `generation`, peer IP, RX buffer, parsed request,
header send offsets, file FD + `file_id_t`, body offsets,
`stage[4096]` (4096 bytes / 4 KiB — one page staging buffer for the chunk
being sent), log reservation flags, deadlines.

> **The state machine is a to-do list stapled to each customer.**
> We never guess. We look at the state and do the next  safe thing.


## 5. One GET, step by step (human + exact mechanics)

Example: `GET /index.html HTTP/1.1` with `Host`, default HTTP/1.1 keep-alive.

### 5.1 Accept — seat the customer

1. Listener readable → `accept`
2. `set_nonblocking` + `set_cloexec` on the new FD
3. Place in a free `clients[]` slot (`MAX_CLIENTS` = 64 seats), `generation++`,
   `inet_ntop` peer IP, `state = READING_REQ`

> **Generation is a guest wristband.**
> Same chair, new guest → old kitchen tickets with the old wristband are ignored
> (stale completions check slot + generation).

### 5.2 Read and parse — `READING_REQ`

1. `recv` into `rx_buf` (may need several `POLLIN` events; bounded by
   `REQ_BUF_SIZE` = 8192 bytes / 8 KiB for the request head)
2. `http_parse_request(buf, len, capacity, &request)`
   - `PARSE_INCOMPLETE` → return to poll
   - `PARSE_FAILED` → `error_status` (400/405/431/414/…) → error response path
   - `PARSE_COMPLETE` → `header_len` marks consumed bytes (pipelining remainder stays)
3. If draining → close (no new requests)
4. `logger_reserve` — if full, set `waiting_for_log`, bump `log_deferred`, return
   (backpressure; do not block the loop; do not silently drop)

Parser details (`http.c`): request line, header names/values, case-insensitive
`Connection` tokens (not naive substring), HTTP/1.1 requires `Host`,
HTTP/1.0 keep-alive is opt-in, unsupported methods → 405.

> **HTTP headers are a letter. `\r\n\r\n` is the blank line before the body.**
> We dont open the letter until that blank line shows up.

### 5.3 Resolve the file — `WAIT_FILE`

1. `http_decode_path`: strip query, percent-decode once, reject bad escapes /
   controls / `..` components; `/` → `/index.html`
2. `submit_open` → worker `IO_JOB_OPEN` with slot + generation + cache epoch
3. Worker: `http_open_file(root_fd, path, …)` — component `openat` with
   `O_RDONLY|O_NOFOLLOW|O_CLOEXEC` (dirs) / `O_NONBLOCK` on final file;
   reject symlinks, directories, FIFOs, non-regular files; `fstat`
4. Completion → event loop verifies generation; on success build headers via
   `http_format_header` (status, MIME from `http_mime_type`, `Content-Length`,
   `Connection`) and enter `SENDING_HEADERS`

MIME covered: `.html` `.css` `.js` `.json` `.png` (+ default octet-stream).

> **`openat` path walking is a museum tour with a guide.**
> Only rooms off the main hall. No `..` tunnels, no symlink portals.
> That is how `../secret.txt` stays forbiden.

### 5.4 Send headers — `SENDING_HEADERS`

1. `send_pending` on `hdr_buf` / `hdr_sent` using `send(..., MSG_NOSIGNAL)`
2. Short write → keep offset; `EAGAIN`/`EWOULDBLOCK` → `send_would_block++`, return 0
3. When done:
   - no body (HEAD or `body_total == 0`) → `finish_transaction`
   - else → `WAIT_PAGE` or `SENDING_BODY` if stage already filled

> **Partial `send` is pouring into a cup that fills halfway.**
> Keep the pitcher. Come back on `POLLOUT`.
> **`send_would_block` is the tally that this really happened** (`make demo-slow`).

### 5.5 Body pages — `WAIT_PAGE` / `SENDING_BODY`

Stream in `WS_PAGE_SIZE` (4096-byte / 4 KiB) chunks — one cache/file page of
body data each, not HTTP headers; never whole-file alocate.

For page index `body_loaded / 4096` (bytes so far ÷ one 4 KiB page):

1. `cache_lookup(&file_id, page_index, stage, &got)`
   - **hit** → `stage_len = got`, `SENDING_BODY`
   - **miss** → `submit_read` (`IO_JOB_READ` / `pread`); on completion
     `cache_insert`, copy into `stage`, then send
2. `SENDING_BODY` uses the same `send_pending` / partial-write logic on `stage`
3. After a full stage send: if `body_sent < body_total` → back to `WAIT_PAGE`

`file_id_t` = device + inode + size + mtime_sec + mtime_nsec (`file_id_from_stat`).

Staging exists so `cache flush` / LRU eviction cannot invalidate bytes still
being sent to a slow client.

Fairness: `PAGES_PER_DRIVE` / `TRANSACTIONS_PER_DRIVE` caps so one hot client
cannot starve others in a single `client_drive` call.

> **Page cache = whiteboard of photocopied book pages.**
> **Staging = photocopy onto the customers tray** before you walk over —
> erasing the whiteboard doesnt blank their tray.

### 5.6 Finish — `finish_transaction`

1. `requests_served++`
2. `logger_append(peer, method, target, status, body bytes or 0 for HEAD)`
3. Clear log reservation
4. Keep-alive: `memmove` unconsumed RX bytes past `header_len`, `reset_response`,
   `READING_REQ`
5. Else: `close_client` (one close path; release file FD, log reservation, slot)

> **Keep-alive = customer stays for another order.**
> **Close = bus the table.**


## 6. HEAD, pipelining, slow readers

| Case | Behavior |
| --- | --- |
| HEAD | Same open/header metadata; `send_body = false`; log bytes 0 |
| Pipelined requests | Leftover bytes in `rx_buf` parsed next, in order |
| Partial / slow client | Offsets + `POLLOUT`; `send_would_block` counts `EAGAIN` |
| HTTP/1.0 | Closes by default unless `Connection: keep-alive` |
| HTTP/1.1 | Persistent unless `Connection: close` |

> **HEAD is sniffing the plate, not eating it.**
> **Pipelining is stacking tickets on the rail.**
> **Slow client = clogged straw — sip-send, dont assume one gulp finishes it.**


## 7. Cache + worker (technical loop)

```
 event loop                            worker
 ─────────                             ──────
 cache_lookup hit? ──yes──► stage+send
        │ no
        ▼
 submit READ (slot, gen, epoch, off) ─► pread into job buffer
        │                               │
        │◄──── completion via notify ───┘
 verify generation / epoch
 cache_insert
 copy to client stage[]
 send_pending
```

Same rings also carry `IO_JOB_OPEN` and `IO_JOB_LOG`.

If the job pool is  saturated: stay in `WAIT_*`, bump `io_deferred`, retry when
`io_jobs_in_use < job_limit`.

Cache (`cache.c`):

- `posix_memalign` pool, `WS_PAGE_SIZE` frames (4096 bytes / 4 KiB = one page
  each), addresses % 4096 == 0 (page-aligned)
- Default `CACHE_DEFAULT_FRAMES` = 64 (64 × 4096 bytes = 256 KiB of cached
  payload)
- LRU: free frame first, else smallest `last_used` tick
- `cache_flush` invalidates frames, increments `epoch`
- `cache stats` via admin: hits, misses, ratio, frames_used/capacity

> **LRU cache is a tiny fridge.** Popular leftovers stay; cold stuff gets tossed.
> **This is an application page cache** — class concept made visible — not a
> claim we replaced teh kernel page cache.


## 8. Admin console

STDIN is in the **same** `poll` array as sockets (`shell.c` / `http_server.c`).

| Command | What it does |
| --- | --- |
| `status` | uptime, `active_clients`, `requests_served`, `bytes_sent`, plus extras (`send_would_block`, children, …) |
| `cache stats` | hit/miss/ratio/frames used |
| `cache flush` | `cache_flush`, print new epoch |
| `exec <cmd>` | async `fork` + `execve("/bin/sh", {"sh","-c",cmd,...})` |
| `shutdown` | `server_begin_shutdown` |
| `help` | list commands |

`exec` details:

1. Refuse if `child_count >= MAX_CHILDREN` or no free slot
2. Child: `setpgid(0,0)`, restore SIGPIPE, stdin ← `/dev/null`, `execve`, `_exit(127)` on failure
3. Parent: `setpgid(pid,pid)`, track PID + start time
4. Reap: `shell_reap_children` → `waitpid(-1, ..., WNOHANG)` in the loop
5. Never blocking-`wait` inside the network path for long commands

> **Admin STDIN is the manager walkie-talkie on the same headset as tables.**
> **`exec` sends a busser — you dont freeze until they return.**
> **A zombie is a busser who finished but never clocked out.**


## 9. Access logging

Required format:

```text
[Timestamp] ClientIP "METHOD /path" Status Bytes
```

Flow:

1. Reserve slot on admit (`logger_reserve`)
2. Append on completion/abort (`logger_append` / release)
3. Periodic / high-water flush → worker `IO_JOB_LOG` writes outside the event loop
4. Shutdown flushes remaining records before joining the worker

Ring: fixed capacity (`LOG_RING_CAPACITY`), FIFO, no silent overwrite of
unread records; admission waits instead.

> **Log ring = circular notepad.**
> Full notepad → stop taking new deli numbers, dont scribble over evidence,
> dont make the waiter do slow pen work mid-rush.


## 10. Shutdown

Lifecycle: `RUNNING → DRAINING → EXIT`

On `shutdown` command or SIGINT/SIGTERM (via self-pipe):

1. `server_begin_shutdown` — close listener; close idle `READING_REQ` clients;
   mark in-flight `keep_alive = false`
2. Drain sends until idle or `SHUTDOWN_DRAIN_MS` deadline (then abort stragglers)
3. `server_close` order:
   - `shell_terminate_children` (SIGTERM to process group, then SIGKILL after grace)
   - flush logs / stop + join worker
   - destroy cache, close root/log FDs, free heap / sync objects

Signal handlers only: bump `sig_atomic_t` + write 1 byte to self-pipe.
No malloc, no cleanup inside the handler,.

> **Signal handlers are the fire alarm, not the fire drill.**
> They yell. The event loop walks the exit plan.


## 11. Where to read in the source

| Concern | File |
| --- | --- |
| `poll` loop, accept, `client_drive`, shutdown | `src/http_server.c` / `.h` |
| Parse, path decode, `openat` walk, MIME, headers | `src/http.c` / `.h` |
| Aligned LRU frames | `src/cache.c` / `.h` |
| Job rings + worker thread + notify pipe | `src/io_worker.c` / `.h` |
| Access-log ring | `src/logger.c` / `.h` |
| Admin commands + children | `src/shell.c` / `.h` |
| CLI, signal self-pipe | `src/main.c` |


## 12. Observe it

```bash
make
./webshell                      # admin on this terminal
# elsewhere:
curl -i http://127.0.0.1:8080/          # default unprivileged port
curl -i --path-as-is http://127.0.0.1:8080/../secret.txt
make test                       # 61 automated tests
make demo-slow                  # forces send_would_block (8388608 B / 8 MiB)
bash tests/load_check.sh ./webshell 10000 50   # 10k reqs, concurrency 50
```

If you remember nothing else:

> **One poll loop owns the customers and the fridge inventory.
> One worker owns the slow disk chores.
> Everything is bounded, resumable, generation-safe, and cleaned up on the way out.**
