"use strict";

const STEPS = [
    ["READING_REQ", "read req"],
    ["WAIT_FILE", "open file"],
    ["SENDING_HEADERS", "headers"],
    ["WAIT_PAGE", "read page"],
    ["SENDING_BODY", "body"],
];

const TRY = [
    ["GET /", "GET /", false, false],
    ["GET /logo.png", "GET /logo.png", false, false],
    ["HEAD /index.html", "HEAD /index.html", false, false],
    ["GET /sub/page.html", "GET /sub/page.html", false, true],
    ["keep-alive x3", "keepalive", false, false],
    ["pipelined pair", "pipeline", false, false],
    ["burst of 20", "burst", false, false],
    ["slow reader, 8 MB", "slow", false, true],
    ["idle connection", "idle", false, false],
    ["GET /../secret.txt", "GET /../secret.txt", true, false],
    ["GET /%2e%2e/secret.txt", "GET /%2e%2e/secret.txt", true, false],
    ["GET /a%2Fb", "GET /a%2Fb", true, false],
    ["GET /link_to_secret.txt", "GET /link_to_secret.txt", true, true],
    ["GET /linkdir/page.html", "GET /linkdir/page.html", true, true],
    ["GET /pipe.fifo", "GET /pipe.fifo", true, true],
    ["GET /private.html", "GET /private.html", true, true],
    ["GET /missing.html", "GET /missing.html", true, false],
    ["POST /", "POST /", true, false],
];

const QUICK = ["status", "cache stats", "cache flush", "exec sleep 5", "exec ls -l /proc/self/fd",
               "exec yes | head -3", "help", "shutdown"];

const ACTORS = ["main", "worker", "kernel", "child", "admin"];

const cursors = { feed: 0, flash: 0, console: 0, flow: 0 };
const feed = [];
const shownActors = new Set(ACTORS);
let paused = false;
let selected = null;
let snap = null;
let gridSize = 0;
let demoButtonsDone = false;

const $ = (id) => document.getElementById(id);

function esc(value)
{
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
}

function bytes(n)
{
    if (n === undefined || n === null)
    {
        return "?";
    }
    if (n < 1024)
    {
        return n + " B";
    }
    if (n < 1024 * 1024)
    {
        return (n / 1024).toFixed(1) + " KB";
    }
    return (n / 1024 / 1024).toFixed(2) + " MB";
}

function clock(ts)
{
    const d = new Date(ts * 1000);
    return d.toTimeString().slice(0, 8) + "." + String(d.getMilliseconds()).padStart(3, "0");
}

function hue(text)
{
    let h = 0;
    for (const ch of text)
    {
        h = (h * 31 + ch.charCodeAt(0)) % 360;
    }
    return h;
}

async function api(path, body)
{
    const options = body === undefined ? {} : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    };
    const response = await fetch(path, options);
    return response.json();
}

/* ----------------------------------------------------------------- render */

function renderStats(s)
{
    const st = s.stats;
    const items = [
        `<span class="phase ${esc(s.phase)}">${esc(s.phase.toUpperCase())}</span>`,
        `pid <b>${esc(s.pid ?? "?")}</b>`,
        `worker tid <b>${esc(s.worker_tid ?? "?")}</b>`,
        `uptime <b>${Math.floor(s.uptime)} s</b>`,
        `requests <b>${esc(st.requests_served ?? 0)}</b>`,
        `sent <b>${bytes(st.bytes_sent ?? 0)}</b>`,
        `active <b>${s.conns.length}</b>/64`,
        `send would-block <b>${esc(st.send_would_block ?? 0)}</b>`,
        `poll() calls <b>${s.loop.polls}</b>`,
        `port <b>${esc(s.config.port)}</b>`,
    ];
    $("stats").innerHTML = items.map((item) => `<span>${item}</span>`).join("");
}

function connCard(c)
{
    const t = c.txn;
    const state = c.state;
    const steps = STEPS.map(([key, label]) =>
    {
        const on = state === key ? `on ${key}` : "";
        return `<div class="step ${on}" data-state="${key}" title="click for what this state means">${label}</div>`;
    }).join("");
    let req = '<span class="muted">waiting for a request</span>';
    let bar = "";
    if (t)
    {
        const cls = t.status ? (t.status < 400 ? "status-ok" : "status-bad") : "";
        req = `${esc(t.method)} ${esc(t.target)} <span class="${cls}">${t.status ? "→ " + t.status : "…"}</span>`;
        if (t.length > 0 && t.method === "GET" && t.status === 200)
        {
            const pct = Math.min(100, Math.round(100 * t.sent / t.length));
            bar = `<div class="bar"><div style="width:${pct}%"></div></div>
                   <div class="meta">${bytes(t.sent)} of ${bytes(t.length)} body</div>`;
        }
    }
    const badges = [];
    if (c.poll !== null && c.poll !== undefined)
    {
        badges.push(`<span class="badge info">poll: ${esc(c.poll)}</span>`);
    }
    if (c.requests > 1)
    {
        badges.push(`<span class="badge good">${c.requests} requests on this socket</span>`);
    }
    if (t && (t.hits || t.misses))
    {
        badges.push(`<span class="badge">cache ${t.hits} hit / ${t.misses} miss</span>`);
    }
    if (c.partial)
    {
        badges.push(`<span class="badge warn">${c.partial} partial writes</span>`);
    }
    if (c.would_block)
    {
        badges.push(`<span class="badge warn">${c.would_block} EAGAIN</span>`);
    }
    if (c.log_wait)
    {
        badges.push(`<span class="badge warn">waiting for a log slot</span>`);
    }
    if (c.reason)
    {
        badges.push(`<span class="badge">${esc(c.reason)}</span>`);
    }
    const sel = selected && selected.type === "conn" && String(selected.key) === String(c.id) ? "selected" : "";
    return `<div class="conn ${sel}" data-conn="${c.id}">
        <div class="conn-head"><b>#${c.id}</b><span class="mono">${esc(c.peer)} · fd ${c.fd}</span></div>
        <div class="pipeline">${steps}</div>
        <div class="req">${req}</div>
        ${bar}
        <div class="badges">${badges.join("")}</div>
    </div>`;
}

function renderConns(s)
{
    $("conns").innerHTML = s.conns.map(connCard).join("");
    $("closed").innerHTML = s.closed.map(connCard).join("");
}

function fdLabel(s, fd)
{
    if (fd === 0)
    {
        return "admin console (stdin)";
    }
    const conn = s.conns.find((c) => c.fd === fd);
    if (conn)
    {
        return `client #${conn.id} ${conn.peer}`;
    }
    const entry = s.fds.find((f) => f.fd === fd);
    return entry ? entry.label : "fd " + fd;
}

function renderLoop(s)
{
    const ready = new Map(s.loop.ready.map(([fd, ev]) => [fd, ev]));
    $("loop-meta").innerHTML = `<span>poll() calls: <b>${s.loop.polls}</b></span>
        <span>last timeout: <b>${esc(s.loop.timeout ?? "?")} ms</b></span>
        <span>interrupted by signals: <b>${s.loop.interrupted}</b></span>`;
    $("pollset").innerHTML = s.loop.interest.map(([fd, ev]) =>
    {
        const r = ready.get(fd);
        return `<div class="pfd ${r ? "ready" : ""}" data-fd="${fd}">
            <span class="mono">fd ${fd}</span><span>${esc(fdLabel(s, fd))}</span>
            <span class="ev">${esc(r ? "▶ " + r : ev)}</span></div>`;
    }).join("") || '<p class="muted">waiting for the first poll()</p>';
}

function renderWorker(s)
{
    const w = s.worker;
    const hist = w.history.map((h) => `${clock(h.ts)}  ${esc(h.state.padEnd(5))} ${esc(h.detail)}`).join("\n");
    $("worker").innerHTML = `<div class="wstate"><div class="wdot ${esc(w.state)}"></div>
        <div><b>${esc(w.state)}</b><div class="meta">${esc(w.detail)}</div></div></div>
        <div class="meta">jobs seen: open ${w.jobs.open} · read ${w.jobs.read} · log ${w.jobs.log}
        · in use now ${esc(s.stats.jobs_in_use ?? "?")}/${esc(s.stats.job_limit ?? "?")}</div>
        <pre class="whist">${hist}</pre>`;
}

function renderCache(s)
{
    const c = s.cache;
    const shown = Math.min(c.capacity, 512);
    const grid = $("cache-grid");
    if (gridSize !== shown)
    {
        gridSize = shown;
        grid.innerHTML = Array.from({ length: shown }, (_, i) => `<div class="frame" data-frame="${i}"></div>`).join("");
    }
    const cells = grid.children;
    for (let i = 0; i < shown; i++)
    {
        const f = c.frames[i];
        const cell = cells[i];
        if (f)
        {
            const h = hue(f.path);
            cell.style.background = `hsl(${h} 45% ${30 + Math.min(f.hits, 10) * 3}%)`;
            cell.title = `frame ${i}: ${f.path.split("/").pop()} page ${f.page}, ${f.hits} hits`;
        }
        else
        {
            cell.style.background = "";
            cell.title = `frame ${i}: free`;
        }
    }
    for (const fl of c.flashes)
    {
        cursors.flash = Math.max(cursors.flash, fl.seq);
        const cell = cells[fl.frame];
        if (!cell)
        {
            continue;
        }
        cell.classList.remove("hit", "insert", "evict", "flush");
        void cell.offsetWidth;
        cell.classList.add(fl.kind);
        setTimeout(() => cell.classList.remove(fl.kind), 350);
    }
    const st = s.stats;
    const used = c.frames.filter((f) => f).length;
    $("cache-meta").innerHTML = `${used}/${c.capacity} frames used${c.capacity > shown ? ` (first ${shown} shown)` : ""}.
        Reconstructed: ${c.hits} hits, ${c.misses} misses, ${c.evictions} evictions.
        Server's own count: ${esc(st.cache_hits ?? "?")} / ${esc(st.cache_misses ?? "?")} / ${esc(st.cache_evictions ?? "?")}
        (hit ratio ${esc(st.hit_ratio ?? "n/a")}, epoch ${esc(st.epoch ?? 0)}).`;
}

function renderLog(s)
{
    const l = s.log;
    const shown = Math.min(l.capacity, 256);
    const slots = Array.from({ length: shown }, (_, i) => `<div class="slot ${i < l.pending ? "full" : ""}"></div>`).join("");
    const last = l.last_ts ? `last flush ${clock(l.last_ts)}, ${l.last_bytes} B` : "no flush yet";
    $("log").innerHTML = `<div class="meta">${l.pending} of ${l.capacity} slots waiting · ${l.written} records written ·
        ${l.flushes} batches · ${last}</div><div class="ring">${slots}</div>
        <div class="meta">Each request reserves a slot before it starts; the worker writes waiting records in one
        append every second or once the ring is half full.</div>`;
}

function renderChildren(s)
{
    $("children").innerHTML = s.children.map((c) => `<div class="child" data-child="${c.pid}">
        <span class="mono">${c.pid}</span><span class="mono">${esc(c.command ?? "(forking)")}</span>
        <span class="cstate ${esc(c.state)}">${esc(c.state)}${c.exit ? "<br>" + esc(c.exit) : ""}</span></div>`).join("")
        || '<p class="muted">none yet; try <code>exec sleep 5</code> in the admin console</p>';
}

function renderConsole(s)
{
    const box = $("console");
    const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 4;
    for (const line of s.console)
    {
        cursors.console = Math.max(cursors.console, line.seq);
        const div = document.createElement("div");
        div.className = line.source === "viz" ? (line.text.startsWith("> ") ? "you" : "viz") : "";
        div.textContent = line.text;
        box.appendChild(div);
    }
    while (box.childElementCount > 400)
    {
        box.removeChild(box.firstChild);
    }
    if (atBottom)
    {
        box.scrollTop = box.scrollHeight;
    }
}

function renderFeed(s)
{
    for (const e of s.feed)
    {
        cursors.feed = Math.max(cursors.feed, e.seq);
        feed.unshift(e);
    }
    feed.length = Math.min(feed.length, 500);
    $("feed").innerHTML = feed.filter((e) => shownActors.has(e.actor)).slice(0, 250).map((e, i) =>
        `<div class="ev-row ${esc(e.kind)} ${e.ref ? "ref" : ""}" data-feed="${e.seq}">
            <span class="t">${clock(e.ts)}</span><span class="actor a-${esc(e.actor)}">${esc(e.actor)}</span>
            <span class="msg">${esc(e.text)}</span></div>`).join("");
}

function renderDemoButtons(s)
{
    if (demoButtonsDone)
    {
        return;
    }
    demoButtonsDone = true;
    const demo = s.config.demo_root;
    $("try").innerHTML = TRY.filter(([, , , needsDemo]) => demo || !needsDemo).map(([label, kind, bad]) =>
        `<button class="${bad ? "bad" : ""}" data-kind="${esc(kind)}">${esc(label)}</button>`).join("");
}

function render(s)
{
    snap = s;
    renderStats(s);
    renderDemoButtons(s);
    Diagram.update(s);
    Diagram.enqueue(s.flows);
    for (const f of s.flows)
    {
        cursors.flow = Math.max(cursors.flow, f.seq);
    }
    renderConns(s);
    renderLoop(s);
    renderWorker(s);
    renderCache(s);
    renderLog(s);
    renderChildren(s);
    renderConsole(s);
    renderFeed(s);
    const banner = document.querySelector(".stopped-banner");
    if (s.phase === "stopped" && !banner)
    {
        const div = document.createElement("div");
        div.className = "stopped-banner";
        div.textContent = "The server has exited. Everything below is its final state; the admin console shows the shutdown summary.";
        document.querySelector("main").prepend(div);
    }
}

/* -------------------------------------------------------------- inspector */

function renderRows(rows)
{
    return `<table class="kv">${rows.map(([k, v, why]) => `<tr><td class="k">${esc(k)}</td><td>
        <div class="v">${esc(v)}</div>${why ? `<div class="why">${esc(why)}</div>` : ""}</td></tr>`).join("")}</table>`;
}

function renderSection(sec)
{
    let html = `<section><h4>${esc(sec.title)}</h4>`;
    if (sec.text)
    {
        html += `<p>${esc(sec.text)}</p>`;
    }
    if (sec.rows)
    {
        html += renderRows(sec.rows);
    }
    if (sec.chain)
    {
        html += '<p class="muted">The worker thread resolves the path one component at a time, relative to the document root descriptor:</p>';
        html += sec.chain.map((step) => `<div class="chain-step ${step.ok ? "" : "fail"}">
            <code>${esc(step.call)}</code> <span class="res">→ ${esc(step.result)}</span>
            ${step.flags.map(([f, why]) => `<div class="flag"><b>${esc(f)}</b> ${esc(why)}</div>`).join("")}</div>`).join("");
    }
    if (sec.file)
    {
        html += "<h4>File permissions</h4>" + renderRows(sec.file);
    }
    if (sec.steps)
    {
        html += `<ol class="steps">${sec.steps.map((st) => `<li><span class="who">${esc(st.by)}</span>
            <code>${esc(st.call)}</code><div class="why muted">${esc(st.why)}</div></li>`).join("")}</ol>`;
    }
    if (sec.code)
    {
        html += `<pre>${sec.code.map(esc).join("\n")}</pre>`;
    }
    return html + "</section>";
}

async function inspect(type, key)
{
    selected = { type, key };
    await refreshInspector();
    $("inspector").scrollTop = 0;
}

async function refreshInspector()
{
    if (!selected)
    {
        return;
    }
    const data = await api(`/api/inspect?type=${encodeURIComponent(selected.type)}&key=${encodeURIComponent(selected.key ?? "")}`);
    $("insp-title").textContent = data.title;
    $("insp-body").innerHTML = data.sections.map(renderSection).join("");
}

function renderDocRoot(items)
{
    const head = '<tr><td class="muted">answer</td><td class="muted">path</td><td class="muted">mode</td><td class="muted">owner</td><td class="muted">why</td></tr>';
    $("docroot").innerHTML = head + items.map((it) => `<tr class="click" data-path="${esc(it.path)}" title="click to request it">
        <td class="code ${it.status === 200 ? "status-ok" : "status-bad"}">${it.status}</td>
        <td class="mono">${esc(it.path)}</td><td class="mono">${esc(it.mode)}</td><td>${esc(it.owner)}</td>
        <td class="muted">${esc(it.why)}</td></tr>`).join("");
}

/* ---------------------------------------------------------------- events */

document.addEventListener("click", (ev) =>
{
    const t = ev.target;
    const step = t.closest("[data-state]");
    if (step)
    {
        inspect("state", step.dataset.state);
        return;
    }
    const conn = t.closest("[data-conn]");
    if (conn)
    {
        inspect("conn", conn.dataset.conn);
        return;
    }
    const pfd = t.closest("[data-fd]");
    if (pfd)
    {
        inspect("fd", pfd.dataset.fd);
        return;
    }
    const frame = t.closest("[data-frame]");
    if (frame)
    {
        inspect("cache", frame.dataset.frame);
        return;
    }
    const child = t.closest("[data-child]");
    if (child)
    {
        inspect("child", child.dataset.child);
        return;
    }
    const kind = t.closest("[data-kind]");
    if (kind)
    {
        api("/api/request", { kind: kind.dataset.kind });
        return;
    }
    const path = t.closest("[data-path]");
    if (path)
    {
        api("/api/request", { kind: "GET " + path.dataset.path });
        return;
    }
    const row = t.closest("[data-feed]");
    if (row)
    {
        const e = feed.find((x) => String(x.seq) === row.dataset.feed);
        if (e && e.ref)
        {
            inspect(e.ref.type, e.ref.id ?? e.ref.pid ?? e.ref.fd ?? e.ref.name ?? "");
        }
        return;
    }
    if (t.closest("#worker-panel"))
    {
        inspect("worker", "");
    }
    else if (t.closest("#log-panel"))
    {
        inspect("log", "");
    }
});

$("process-btn").addEventListener("click", () => inspect("process", ""));
$("pause-btn").addEventListener("click", () =>
{
    paused = !paused;
    $("pause-btn").textContent = paused ? "resume" : "pause";
});

$("console-form").addEventListener("submit", (ev) =>
{
    ev.preventDefault();
    const input = $("console-input");
    if (input.value.trim())
    {
        api("/api/command", { text: input.value });
    }
    input.value = "";
});

$("quick").innerHTML = QUICK.map((q) => `<button type="button" data-quick="${esc(q)}">${esc(q)}</button>`).join("");
$("quick").addEventListener("click", (ev) =>
{
    const b = ev.target.closest("[data-quick]");
    if (b)
    {
        api("/api/command", { text: b.dataset.quick });
    }
});

$("filters").innerHTML = ACTORS.map((a) =>
    `<label><input type="checkbox" data-actor="${a}" checked> <span class="actor a-${a}">${a}</span></label>`).join("");
$("filters").addEventListener("change", (ev) =>
{
    const a = ev.target.dataset.actor;
    if (ev.target.checked)
    {
        shownActors.add(a);
    }
    else
    {
        shownActors.delete(a);
    }
    if (snap)
    {
        renderFeed({ feed: [] });
    }
});

/* ------------------------------------------------------------------ loops */

async function tick()
{
    if (!paused)
    {
        try
        {
            const s = await api(`/api/snapshot?feed=${cursors.feed}&flash=${cursors.flash}&console=${cursors.console}&flow=${cursors.flow}`);
            render(s);
        }
        catch (err)
        {
            $("stats").innerHTML = '<span class="phase stopped">VISUALIZER OFFLINE</span>';
        }
    }
    setTimeout(tick, 250);
}

async function inspectorLoop()
{
    if (!paused && selected)
    {
        try
        {
            await refreshInspector();
        }
        catch (err)
        {
            /* the next round retries */
        }
    }
    setTimeout(inspectorLoop, 1500);
}

async function docRootLoop()
{
    try
    {
        renderDocRoot(await api("/api/docroot"));
    }
    catch (err)
    {
        /* the next round retries */
    }
    setTimeout(docRootLoop, 10000);
}

function setMaximized(panel, on)
{
    document.querySelectorAll(".panel.maximized").forEach((p) =>
    {
        p.classList.remove("maximized");
        p.querySelector(".maxbtn").textContent = "⛶";
    });
    if (on)
    {
        panel.classList.add("maximized");
        panel.querySelector(".maxbtn").textContent = "✕";
    }
    document.body.classList.toggle("has-max", on);
}

document.querySelectorAll(".panel > h2").forEach((h2) =>
{
    const button = document.createElement("button");
    button.className = "maxbtn";
    button.type = "button";
    button.title = "full screen (Esc to close)";
    button.textContent = "⛶";
    button.addEventListener("click", (ev) =>
    {
        ev.stopPropagation();
        const panel = h2.parentElement;
        setMaximized(panel, !panel.classList.contains("maximized"));
    });
    h2.appendChild(button);
});

document.addEventListener("keydown", (ev) =>
{
    if (ev.key === "Escape" && document.querySelector(".panel.maximized"))
    {
        setMaximized(null, false);
    }
});

document.querySelectorAll("[data-speed]").forEach((b) =>
    b.addEventListener("click", () => Diagram.setSpeed(b.dataset.speed)));

Diagram.build();
tick();
inspectorLoop();
docRootLoop();
