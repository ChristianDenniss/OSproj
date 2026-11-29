# How webshell actually works (human version)

This is the “explain it like I’m talking” walkthrough. Same server as the
official `README.md`, just less textbook.

One-liner for the whole project:

> **webshell is basically a tiny nginx we built by hand** — one polite waiter
> taking orders from every table at once, plus one kitchen guy who only does
> the slow disk work.


## The two people running the restaurant

There is **one process**, but inside it there are two roles:

1. **The event loop** (front of house)
   - Talks to browsers (sockets)
   - Talks to you on the keyboard (admin STDIN)
   - Owns the menu board / cache metadata
   - Never stands still waiting on the oven

2. **The I/O worker** (kitchen)
   - Opens files, reads 4 KB chunks, writes `access.log`
   - Never walks out and talks to a customer directly

```
 browsers ──► [ event loop / poll ] ──jobs──► [ worker ]
                   ▲                         │
                   └──── “done” pipe ────────┘
 you typing ──► admin commands into the same poll loop
```

Sticky line:

> **`poll` is the waiter’s headset.** It does not cook. It just says
> “table 3’s ready / kitchen dinged / boss typed something.”


## Why not one thread per client?

That’s the Express/Go “spawn a handler” comfort zone.

Here the assignment wants the low-level version: **one loop juggling many
sockets**. Thread-per-client would hide the thing we’re supposed to show.

Sticky line:

> **Thread-per-client is hiring a personal waiter per table.**
> **`poll` is one waiter with a checklist of every table.**


## Why a worker thread exists at all

Making a socket nonblocking means network calls can say “not yet.”

Reading a normal file off disk can **still freeze you**.

If the event loop itself did `read(file)`, one slow disk hit stalls every
browser. So the loop writes a sticky note to the kitchen and keeps serving.

Sticky line:

> **Nonblocking sockets are “I’ll text you back.”**
> **Disk reads are still “standing at the counter.”**
> **The worker is the guy we send to the counter so the waiter doesn’t freeze.**


## What a connection is (state machine in plain English)

Each client is a little checklist of where we are:

```
READING_REQ      → still collecting the HTTP ask
WAIT_FILE        → kitchen is opening/statting the file
SENDING_HEADERS  → pushing the HTTP header text out
WAIT_PAGE        → need the next 4 KB chunk (cache or disk)
SENDING_BODY     → pushing that chunk out
then either next request (keep-alive) or hang up
```

Sticky line:

> **The state machine is just a to-do list stapled to each customer.**
> We never guess. We look at the state and do the next safe thing.


## One GET from click to bytes

Imagine: `GET /index.html HTTP/1.1`

### 1) Accept — seat the customer

New TCP connection shows up on the listening socket.

We `accept`, mark the FD nonblocking, drop them in a free seat
(`MAX_CLIENTS` seats), stamp a **generation** number, save their IP.

Sticky line:

> **Generation is a guest wristband.**
> If they leave and someone else sits in the same chair, old kitchen tickets
> with the old wristband get ignored.


### 2) Read the request — take the order in pieces

Browsers can dribble the request. We `recv` into a buffer until we see the
blank line `\r\n\r\n` that means “headers are done.”

Parser (`http_parse_request`) then figures out method, path, version,
keep-alive, etc.

Sticky line:

> **HTTP headers are a letter. `\r\n\r\n` is the blank line before the body.**
> We don’t open the letter until the blank line shows up.


### 3) Reserve a log line — grab a ticket stub first

Before we really serve, we reserve a slot in the access-log ring.

If the log is backed up, we wait to admit more work instead of “forgetting”
to log or freezing the whole server.

Sticky line:

> **Log reserve is taking a number at the deli before they make your sandwich.**
> No number, no sandwich — but the line doesn’t lock up the building.


### 4) Open the file safely — don’t leave the restaurant

Path decoding strips `?query`, percent-decodes once, kills `..` tricks.

Then the **worker** walks the path under the `www` root using `openat` +
`O_NOFOLLOW` — folder by folder — like a bouncer checking each door.

Symlinks and weird special files get rejected. `secret.txt` outside `www`
stays outside.

Sticky line:

> **`openat` path walking is a museum tour with a guide.**
> You only enter rooms off the main hall. No secret tunnels (`..`), no
> “this door is actually a portal” (symlinks).


### 5) Send headers — announce what you’re about to ship

We build status / Content-Type / Content-Length / Connection and `send`.

`send` can accept only part of it. That’s normal. We remember the offset and
come back when `poll` says writable again.

Every time we hit `EAGAIN`, we bump `send_would_block`.

Sticky line:

> **Partial `send` is pouring a drink into a cup that fills halfway.**
> You don’t throw the pitcher out. You wait and pour the rest.
> **`send_would_block` is the tally mark that this actually happened.**


### 6) Send the body in 4 KB pages — not the whole file at once

Big files are not `malloc`’d whole. We go page by page (4096 bytes):

1. Check cache
2. Hit → copy into this client’s private `stage` buffer → send
3. Miss → kitchen `pread`s that page → we insert into cache → copy → send
4. Repeat until done

Why copy to `stage`? Because cache can flush/evict while a slow client is
still sipping. We don’t want to be mid-send holding a rug someone yanked.

Sticky line:

> **The page cache is a whiteboard of photocopies of book pages.**
> **Staging is photocopying the page onto the customer’s tray** before you
> walk it over — so erasing the whiteboard doesn’t blank their tray.


### 7) Finish — close the ticket

Count the request, fill the log line, then either:

- keep-alive: shift any leftover pipelined bytes and take the next order, or
- close the seat

Sticky line:

> **Keep-alive is the customer staying at the table for another order.**
> **Closing is busing the table.**


## HEAD, pipelining, “slow reader”

- **HEAD** = same trip to the kitchen for size/type, but you don’t carry the
  food out. Still tell them how big it would have been.
- **Pipelining** = they slid two order slips across at once; we do them in
  order from the same buffer.
- **Slow reader** = their mouth is tiny; our pour (`send`) keeps pausing.
  That’s what `make demo-slow` proves.

Sticky line:

> **HEAD is sniffing the plate, not eating it.**
> **Pipelining is stacking tickets on the rail.**
> **A slow client is a clogged straw — the server must sip-send, not assume
> one gulp finishes the drink.**


## Cache in one breath

Fixed pool of 64 frames × 4096 bytes (by default). Addresses are page-aligned.

LRU = when full, kick out the page we haven’t touched in the longest time.

Keys include device/inode/size/mtime so “same path, new file” doesn’t serve
yesterday’s bytes by accident.

Admin:

- `cache stats` → scoreboard
- `cache flush` → erase the whiteboard, bump epoch so old in-flight kitchen
  results don’t repopulate it like zombies

Sticky line:

> **LRU cache is a tiny fridge.** Popular leftovers stay. Weird old stuff
> gets tossed when you need shelf space.
> **Our cache is not the kernel’s cache** — it’s the app-level demo of the
> idea from class.


## Admin console

Your keyboard is just another FD in `poll`.

| Command | Plain English |
| --- | --- |
| `status` | dashboard: uptime, clients, requests, bytes |
| `cache stats` | fridge scoreboard |
| `cache flush` | empty the fridge |
| `exec <cmd>` | run a helper script in the back without pausing service |
| `shutdown` | start closing time |

`exec` forks a child and **does not wait in the network loop**. Kids get
reaped later with nonblocking `waitpid`.

Sticky line:

> **Admin STDIN is the manager walkie-talkie on the same headset as tables.**
> **`exec` is telling a busser to go do a task — you don’t stand there frozen
> until they get back.**
> **A zombie process is a busser who finished but never clocked out.**


## Access log

Ring buffer in memory → worker periodically dumps batches to `access.log`.

Format is basically a security-camera caption per request:

`[time] ip "METHOD /path" status bytes`

Sticky line:

> **The log ring is a circular notepad.**
> When it’s full we stop taking new numbered tickets instead of scribbling
> over old evidence or making the waiter do slow pen work mid-rush.


## Shutdown / closing time

1. Stop seating new customers (close listener)
2. Kick idle lingerers
3. Finish (or time-limit) plates already walking out
4. Flush the notepad to disk
5. Tell helpers to go home (SIGTERM, then SIGKILL if needed)
6. Join the kitchen thread, free memory, exit clean under ASan

Signals (Ctrl+C) do almost nothing themselves — they just ring a tiny bell
pipe so the loop wakes up and does shutdown properly.

Sticky line:

> **Signal handlers are a fire alarm, not the fire drill.**
> They yell. The event loop walks the exit plan.


## Where the code lives (if someone says “show me”)

| “Where’s the ___?” | File |
| --- | --- |
| waiter / poll loop | `src/http_server.c` |
| reading the order / path bouncer | `src/http.c` |
| fridge | `src/cache.c` |
| kitchen | `src/io_worker.c` |
| notepad | `src/logger.c` |
| walkie-talkie + helpers | `src/shell.c` |
| startup + alarm bell | `src/main.c` |


## Try it yourself

```bash
make
./webshell
# other terminal:
curl -i http://127.0.0.1:8080/
make test
make demo-slow          # proves the half-pour / EAGAIN thing
bash tests/load_check.sh
```

If you remember nothing else, remember this:

> **One poll loop owns the customers and the fridge inventory.
> One worker owns the slow disk chores.
> Everything is bounded, resumable, and cleaned up on the way out.**
