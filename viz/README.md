# webshell live

Browser UI for the presentation. Runs `webshell-release` under the hood; `topics` in admin lines up with the checklist.

```bash
make live
```

- webshell: http://127.0.0.1:8088/
- webshell live: http://127.0.0.1:8090/

`run.py` serves the React build and `/api/*`. `state.py` parses `[status]` / `[cache]` from admin stdout.

Rebuild UI: `make ui` (needs Node 18+).