# webshell live demo UI

Required **browser dashboard** for the CS 3404 live presentation (checklist matches `topics` in admin). It runs beside
`webshell-release`, polls admin output (`status`, `cache stats`), mirrors the
admin console, drives demo HTTP traffic, and shows document-root security verdicts.

**No strace, no syscall modeling**: only the React UI and lightwieght Python glue.

## Quick start

```bash
make live               # builds UI + runs python3 viz/run.py (same as live-view)
```

- HTTP server: http://127.0.0.1:8088/
- webshell live: http://127.0.0.1:8090/

Routes: **Overview**, **Live demo**, **Architecture**, **Admin console**, **Demo traffic**, **Document root** (sidebar on desktop, bottom nav on mobile). No Troj logo, text header only.

## Layout

| File | Role |
| --- | --- |
| `run.py` | Spawn server, poll admin, REST API, serve `static/build/` |
| `state.py` | Parse `[status]` / `[cache]` lines into JSON snapshots |
| `explain.py` | Path verdicts and reference copy for inspect/docroot |
| `ui/` | Vite + React (Troj components vendored under `ui/src/troj/`) |
| `static/build/` | Production bundle (`make viz-ui`), shipped in `make package` |

## Rebuild UI

```bash
make viz-ui    # Node 18+
```

## API (loopback only)

- `GET /api/snapshot?console=<seq>`: metrics + new console lines
- `GET /api/docroot`: file list with predicted status
- `GET /api/inspect?type=&key=`: static help text
- `POST /api/command`: `{ "text": "status" }` to server stdin
- `POST /api/request`: `{ "kind": "GET /" }` demo client