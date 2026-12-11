# CS 3404 Capstone: webshell

Christian Dennis · 3729509 · UNB Saint John · Fall 2026 · Track B

## Quick start

```bash
make live
# if ports are busy from an old session:  make live-stop && make live
```

| URL | What |
| --- | --- |
| http://127.0.0.1:8090/ | **webshell live** (`viz/`: checklist, metrics, admin mirror, demo traffic) |
| http://127.0.0.1:8088/ | **webshell** HTTP docroot |

The UI talks to the live process (admin I/O + synthetic HTTP). Not strace, not a mock.  
`topics` in admin matches the web checklist (0-11). More: **`viz/README.md`**.

```bash
make live ARGS='--port 9080 --ui-port 8091'   # if 8088/8090 are busy
```

## Contents

- **`webshell`**: C11 server, ASan/UBSan build; **`webshell-release`** for demo/package.
- **`viz/`**: React UI + `run.py`; prebuilt in **`viz/static/build/`** (Node only if rebuilding).

## Server (summary)

One process, two threads: main thread `poll(2)` + HTTP; worker `openat`/`pread` + log on mutex-backed job rings. Non-blocking sockets (`EAGAIN`, `send_would_block`). 4 KiB page cache (LRU). `openat` + `O_NOFOLLOW` under docroot FD. Admin on stdin while serving. Graceful shutdown (`shutdown` / SIGTERM, reap exec children, join worker); deadline aborts stragglers. SIGCHLD + `waitpid(WNOHANG)` to avoid zombies.

Sources: `main.c`, `http_server.c`, `http.c`, `cache.c`, `io_worker.c`, `logger.c`, `shell.c`.

## Makefile

```
make          # ./webshell (sanitizers)
make release  # webshell-release
make test     # cache_test + 62 Python tests
make demo-slow
make ui       # dashboard bundle (Node 18+)
make live     # ui + viz/run.py
make package  # cs3404_capstone_3729509.tar.gz
```

Default: `-p 8088 -r ./www -c 64` frames (8088 avoids common Windows Postgres on 8080). Admin: `status`, `cache stats`, `cache flush`, `exec`, `topics`, `shutdown`, `help`.

## Out of scope

Plain HTTP only. HTTPS future implementation story/idea is in the dashboard Architecture tab (proxy or TLS library later).