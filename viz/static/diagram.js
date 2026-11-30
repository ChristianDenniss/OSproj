"use strict";

/* Live architecture diagram. Boxes are the parts of the server; each moving dot is one system call
   or message between them, replayed in order from the trace at a speed a person can follow. */

const SVG_NS = "http://www.w3.org/2000/svg";
const VIEW_W = 1124;
const VIEW_H = 600;
const SLOT_MAX = 10;
const SLOT_H = 44;
const SLOT_GAP = 9;

const NODES = {
    listener: { x: 220, y: 20, w: 160, h: 60, title: "listening socket", tip: "accept() hands each new client a socket" },
    stdin: { x: 430, y: 20, w: 220, h: 60, title: "admin console (stdin)", tip: "commands typed by the operator" },
    disk: { x: 900, y: 20, w: 200, h: 60, title: "www/ on disk", tip: "openat, fstat and pread64 happen only here" },
    main: { x: 430, y: 130, w: 220, h: 170, title: "main thread: event loop", tip: "one poll() watches every descriptor; it never blocks on disk" },
    notify: { x: 700, y: 130, w: 150, h: 56, title: "notify pipe", tip: "worker writes 1 byte per finished job" },
    worker: { x: 900, y: 130, w: 200, h: 150, title: "I/O worker thread", tip: "does the blocking work so the loop does not" },
    children: { x: 220, y: 370, w: 160, h: 130, title: "exec children", tip: "fork, setup, exec, reap" },
    selfpipe: { x: 430, y: 370, w: 220, h: 56, title: "signal self-pipe", tip: "turns signals into poll() events" },
    cache: { x: 700, y: 370, w: 200, h: 150, title: "page cache (LRU)", tip: "4 KB frames; a hit skips the disk" },
    ring: { x: 950, y: 370, w: 150, h: 60, title: "log ring", tip: "bounded buffer of access records" },
    logfile: { x: 950, y: 470, w: 150, h: 56, title: "access.log", tip: "O_APPEND, written in batches" },
    kernel: { x: 220, y: 535, w: 160, h: 50, title: "kernel", tip: "signals: SIGCHLD, SIGINT, SIGTERM" },
};

const EDGES = {
    "listener>main": [[300, 80], [300, 165], [430, 165]],
    "stdin>main": [[540, 80], [540, 130]],
    "main>worker": [[650, 235], [900, 235]],
    "worker>notify": [[900, 150], [850, 150]],
    "notify>main": [[700, 150], [650, 150]],
    "worker>disk": [[975, 130], [975, 80]],
    "disk>worker": [[1025, 80], [1025, 130]],
    "worker>cache": [[930, 280], [930, 352], [820, 352], [820, 370]],
    "cache>main": [[700, 445], [675, 445], [675, 265], [650, 265]],
    "main>ring": [[620, 300], [620, 335], [1000, 335], [1000, 370]],
    "ring>worker": [[1060, 370], [1060, 280]],
    "worker>logfile": [[1100, 250], [1114, 250], [1114, 498], [1100, 498]],
    "main>selfpipe": [[500, 300], [500, 370]],
    "selfpipe>main": [[580, 370], [580, 300]],
    "kernel>main": [[380, 560], [405, 560], [405, 285], [430, 285]],
    "main>children": [[455, 300], [455, 345], [300, 345], [300, 370]],
    "children>kernel": [[300, 500], [300, 535]],
    "children>children": [[380, 405], [396, 405], [396, 455], [380, 455]],
};

const SPEEDS = { slow: 900, normal: 260, fast: 60 };

const Diagram = (() =>
{
    const queue = [];
    const particles = [];
    const slots = new Map();
    const nodeEls = {};
    let svg = null;
    let gap = SPEEDS.normal;
    let primed = false;
    let lastSnap = null;
    let cacheCells = [];
    let cacheCount = 0;
    let lastPolls = 0;

    function el(name, attrs, parent)
    {
        const node = document.createElementNS(SVG_NS, name);
        for (const [k, v] of Object.entries(attrs || {}))
        {
            node.setAttribute(k, v);
        }
        if (parent)
        {
            parent.appendChild(node);
        }
        return node;
    }

    function clip(text, n)
    {
        text = String(text ?? "");
        return text.length > n ? text.slice(0, n - 1) + "…" : text;
    }

    function polyline(points)
    {
        return points.map((p) => p.join(",")).join(" ");
    }

    /* ------------------------------------------------------------ build */

    function build()
    {
        const host = document.getElementById("diagram");
        svg = el("svg", { viewBox: `0 0 ${VIEW_W} ${VIEW_H}`, class: "dsvg" }, host);
        const defs = el("defs", {}, svg);
        const marker = el("marker", { id: "arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 6, markerHeight: 6,
                                      orient: "auto-start-reverse" }, defs);
        el("path", { d: "M0,0 L10,5 L0,10 z", class: "arrowhead" }, marker);

        el("text", { x: 95, y: 12, class: "col-title", "text-anchor": "middle" }, svg).textContent = "clients (one socket each)";
        el("line", { x1: 195, y1: 20, x2: 195, y2: 580, class: "bus" }, svg);

        const edgeLayer = el("g", { class: "edges" }, svg);
        for (const [key, points] of Object.entries(EDGES))
        {
            el("polyline", { points: polyline(points), class: "edge", "data-edge": key, "marker-end": "url(#arrow)" }, edgeLayer);
        }

        for (const [name, n] of Object.entries(NODES))
        {
            const g = el("g", { class: `node node-${name}`, "data-node": name }, svg);
            el("title", {}, g).textContent = n.tip + " (click for permissions and why)";
            el("rect", { x: n.x, y: n.y, width: n.w, height: n.h, rx: 8 }, g);
            el("text", { x: n.x + 10, y: n.y + 18, class: "ntitle" }, g).textContent = n.title;
            const lines = [];
            const room = name === "cache" ? 1 : Math.floor((n.h - 26) / 16);
            for (let i = 0; i < room; i++)
            {
                lines.push(el("text", { x: n.x + 10, y: n.y + 36 + i * 16, class: "nline" }, g));
            }
            nodeEls[name] = { g, lines };
        }

        const cache = NODES.cache;
        el("g", { class: "cache-cells", id: "dcache" }, nodeEls.cache.g);
        nodeEls.cache.lines[0].setAttribute("y", cache.y + cache.h - 10);
        const ring = NODES.ring;
        el("rect", { x: ring.x + 10, y: ring.y + 40, width: ring.w - 20, height: 10, rx: 3, class: "ringbg" }, nodeEls.ring.g);
        nodeEls.ring.bar = el("rect", { x: ring.x + 10, y: ring.y + 40, width: 0, height: 10, rx: 3, class: "ringfill" }, nodeEls.ring.g);
        nodeEls.ring.lines.length = 1;

        el("g", { id: "dslots" }, svg);
        el("g", { id: "dparticles" }, svg);

        svg.addEventListener("click", onClick, true);
        setupZoom(host);
        requestAnimationFrame(animate);
        setTimeout(playLoop, gap);
    }

    /* ------------------------------------------------------- zoom, pan */

    const view = { x: 0, y: 0, w: VIEW_W, h: VIEW_H };
    let dragged = false;

    function applyView()
    {
        svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
    }

    function toSvg(clientX, clientY)
    {
        const pt = svg.createSVGPoint();
        pt.x = clientX;
        pt.y = clientY;
        return pt.matrixTransform(svg.getScreenCTM().inverse());
    }

    function zoomAt(factor, cx, cy)
    {
        const w = Math.min(VIEW_W * 1.5, Math.max(VIEW_W / 8, view.w * factor));
        const scale = w / view.w;
        view.x = cx - (cx - view.x) * scale;
        view.y = cy - (cy - view.y) * scale;
        view.w = w;
        view.h = view.h * scale;
        applyView();
    }

    function resetView()
    {
        Object.assign(view, { x: 0, y: 0, w: VIEW_W, h: VIEW_H });
        applyView();
    }

    function setupZoom(host)
    {
        const bar = document.createElement("div");
        bar.className = "dzoom";
        bar.innerHTML = '<button type="button" data-z="in" title="zoom in">+</button>'
            + '<button type="button" data-z="out" title="zoom out">−</button>'
            + '<button type="button" data-z="fit" title="fit everything">fit</button>';
        host.appendChild(bar);
        bar.addEventListener("click", (ev) =>
        {
            const b = ev.target.closest("[data-z]");
            if (!b)
            {
                return;
            }
            ev.stopPropagation();
            const cx = view.x + view.w / 2;
            const cy = view.y + view.h / 2;
            if (b.dataset.z === "in")
            {
                zoomAt(0.75, cx, cy);
            }
            else if (b.dataset.z === "out")
            {
                zoomAt(1 / 0.75, cx, cy);
            }
            else
            {
                resetView();
            }
        });

        svg.addEventListener("wheel", (ev) =>
        {
            ev.preventDefault();
            const p = toSvg(ev.clientX, ev.clientY);
            zoomAt(ev.deltaY > 0 ? 1.15 : 1 / 1.15, p.x, p.y);
        }, { passive: false });

        let start = null;
        svg.addEventListener("pointerdown", (ev) =>
        {
            if (ev.button !== 0)
            {
                return;
            }
            start = { x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y, id: ev.pointerId };
            dragged = false;
        });
        svg.addEventListener("pointermove", (ev) =>
        {
            if (!start)
            {
                return;
            }
            const dx = ev.clientX - start.x;
            const dy = ev.clientY - start.y;
            if (!dragged && Math.hypot(dx, dy) < 5)
            {
                return;
            }
            if (!dragged)
            {
                dragged = true;
                svg.setPointerCapture(start.id);
                svg.classList.add("grabbing");
            }
            const perPixel = view.w / svg.getBoundingClientRect().width;
            view.x = start.vx - dx * perPixel;
            view.y = start.vy - dy * perPixel;
            applyView();
        });
        const end = () =>
        {
            start = null;
            svg.classList.remove("grabbing");
        };
        svg.addEventListener("pointerup", end);
        svg.addEventListener("pointercancel", end);
        svg.addEventListener("dblclick", (ev) =>
        {
            const p = toSvg(ev.clientX, ev.clientY);
            zoomAt(0.6, p.x, p.y);
        });
    }

    function buildCache(capacity)
    {
        const shown = Math.min(capacity, 128);
        if (shown === cacheCount)
        {
            return;
        }
        cacheCount = shown;
        const g = document.getElementById("dcache");
        g.innerHTML = "";
        const n = NODES.cache;
        const cols = 16;
        const size = 9;
        const step = 11;
        cacheCells = [];
        for (let i = 0; i < shown; i++)
        {
            const x = n.x + 12 + (i % cols) * step;
            const y = n.y + 28 + Math.floor(i / cols) * step;
            cacheCells.push(el("rect", { x, y, width: size, height: size, rx: 2, class: "dcell", "data-frame": i }, g));
        }
    }

    /* ----------------------------------------------------------- slots */

    function slotY(i)
    {
        return 20 + i * (SLOT_H + SLOT_GAP);
    }

    function ensureSlot(cid)
    {
        if (cid === null || cid === undefined)
        {
            return null;
        }
        let slot = slots.get(cid);
        if (slot)
        {
            return slot;
        }
        const used = new Set([...slots.values()].map((s) => s.i));
        let i = 0;
        while (used.has(i) && i < SLOT_MAX)
        {
            i++;
        }
        if (i >= SLOT_MAX)
        {
            const victim = [...slots.values()].sort((a, b) => (b.closing ? 1 : 0) - (a.closing ? 1 : 0) || a.born - b.born)[0];
            removeSlot(victim.cid);
            i = victim.i;
        }
        const y = slotY(i);
        const g = el("g", { class: "slot", "data-conn": cid }, document.getElementById("dslots"));
        el("title", {}, g).textContent = "client socket (click for flags and why)";
        el("rect", { x: 10, y, width: 170, height: SLOT_H, rx: 7 }, g);
        const top = el("text", { x: 20, y: y + 17, class: "ntitle" }, g);
        const bottom = el("text", { x: 20, y: y + 34, class: "nline" }, g);
        el("polyline", { points: polyline([[180, y + 22], [195, y + 22]]), class: "edge" }, g);
        slot = { cid, i, g, top, bottom, req: "connecting", status: null, closing: false, born: performance.now() };
        slots.set(cid, slot);
        paintSlot(slot);
        return slot;
    }

    function removeSlot(cid)
    {
        const slot = slots.get(cid);
        if (slot)
        {
            slot.g.remove();
            slots.delete(cid);
        }
    }

    function paintSlot(slot)
    {
        slot.top.textContent = clip(`#${slot.cid}  ${slot.req}`, 24);
        const live = lastSnap && lastSnap.conns.find((c) => c.id === slot.cid);
        let line = slot.closing ? "closed" : "connected";
        if (live)
        {
            line = `${live.state.toLowerCase()}${live.poll ? " · " + live.poll : ""}`;
        }
        if (slot.status)
        {
            line = `${slot.status} · ${line}`;
        }
        slot.bottom.textContent = clip(line, 26);
        slot.g.classList.toggle("bad", !!slot.status && slot.status >= 400);
        slot.g.classList.toggle("ok", !!slot.status && slot.status < 400);
        slot.g.classList.toggle("closing", slot.closing);
    }

    function slotPath(slot, toMain)
    {
        const y = slotY(slot.i);
        if (!toMain)
        {
            return [[180, y + 14], [190, y + 14], [190, 50], [220, 50]];
        }
        return [[180, y + 30], [200, y + 30], [200, 110], [415, 110], [415, 200], [430, 200]];
    }

    function applyToSlot(slot, f)
    {
        if (f.label.startsWith("recv: "))
        {
            slot.req = f.label.slice(6);
            slot.status = null;
        }
        else if (f.label.startsWith("send: ") && f.label.endsWith(" headers"))
        {
            slot.status = parseInt(f.label.slice(6), 10) || null;
        }
        else if (f.kind === "close")
        {
            slot.closing = true;
            const cid = slot.cid;
            setTimeout(() =>
            {
                const s = slots.get(cid);
                if (s && s.closing)
                {
                    removeSlot(cid);
                }
            }, Math.max(1500, gap * 6));
        }
        paintSlot(slot);
    }

    /* --------------------------------------------------------- playback */

    function pathFor(f)
    {
        if (f.src === "client" || f.dst === "client")
        {
            const slot = ensureSlot(f.cid);
            if (!slot)
            {
                return null;
            }
            applyToSlot(slot, f);
            const other = f.src === "client" ? f.dst : f.src;
            const points = slotPath(slot, other === "main");
            return f.src === "client" ? points : [...points].reverse();
        }
        const key = `${f.src}>${f.dst}`;
        if (EDGES[key])
        {
            return EDGES[key];
        }
        const back = EDGES[`${f.dst}>${f.src}`];
        return back ? [...back].reverse() : null;
    }

    function measure(points)
    {
        const segs = [];
        let total = 0;
        for (let i = 1; i < points.length; i++)
        {
            const [x1, y1] = points[i - 1];
            const [x2, y2] = points[i];
            const len = Math.hypot(x2 - x1, y2 - y1);
            segs.push({ x1, y1, x2, y2, len });
            total += len;
        }
        return { segs, total };
    }

    function pointAt(m, t)
    {
        let d = t * m.total;
        for (const s of m.segs)
        {
            if (d <= s.len || s === m.segs[m.segs.length - 1])
            {
                const r = s.len ? Math.min(1, d / s.len) : 1;
                return [s.x1 + (s.x2 - s.x1) * r, s.y1 + (s.y2 - s.y1) * r];
            }
            d -= s.len;
        }
        return [0, 0];
    }

    function describe(f)
    {
        let text = f.label;
        if (f.count > 1)
        {
            text += ` ×${f.count}`;
        }
        if (f.size > 0 && typeof bytes === "function")
        {
            text += ` (${bytes(f.size)})`;
        }
        return text;
    }

    function play(f)
    {
        const points = pathFor(f);
        if (!points)
        {
            return;
        }
        const layer = document.getElementById("dparticles");
        const g = el("g", { class: `particle k-${f.kind}` }, layer);
        el("circle", { r: f.count > 1 ? 7 : 5 }, g);
        const label = el("text", { x: 10, y: -8 }, g);
        label.textContent = clip(describe(f), 44);
        const edge = svg.querySelector(`[data-edge="${f.src}>${f.dst}"]`) || svg.querySelector(`[data-edge="${f.dst}>${f.src}"]`);
        if (edge)
        {
            edge.classList.add("hot");
            setTimeout(() => edge.classList.remove("hot"), 500);
        }
        const duration = Math.min(1800, Math.max(380, gap * 2.6));
        particles.push({ g, label, m: measure(points), start: performance.now(), duration, dst: f.dst, flipped: false });
        caption(f);
    }

    function pulse(name)
    {
        const node = nodeEls[name];
        if (!node)
        {
            return;
        }
        node.g.classList.remove("pulse");
        void node.g.getBBox();
        node.g.classList.add("pulse");
    }

    function animate(now)
    {
        for (let i = particles.length - 1; i >= 0; i--)
        {
            const p = particles[i];
            const t = Math.min(1, (now - p.start) / p.duration);
            const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
            const [x, y] = pointAt(p.m, eased);
            p.g.setAttribute("transform", `translate(${x.toFixed(1)},${y.toFixed(1)})`);
            const flip = x > VIEW_W - 260;
            if (flip !== p.flipped)
            {
                p.flipped = flip;
                p.label.setAttribute("x", flip ? -10 : 10);
                p.label.setAttribute("text-anchor", flip ? "end" : "start");
            }
            if (t >= 1)
            {
                p.g.remove();
                particles.splice(i, 1);
                pulse(p.dst);
            }
        }
        requestAnimationFrame(animate);
    }

    function playLoop()
    {
        const n = queue.length;
        const batch = n > 300 ? Math.ceil(n / 30) : n > 100 ? 4 : n > 40 ? 2 : 1;
        for (let i = 0; i < batch && queue.length; i++)
        {
            play(queue.shift());
        }
        const waiting = document.getElementById("dqueue");
        if (waiting)
        {
            waiting.textContent = queue.length ? `${queue.length} events queued for replay` : "live";
        }
        setTimeout(playLoop, gap);
    }

    function enqueue(flows)
    {
        if (!primed)
        {
            primed = true;
            return;
        }
        for (const f of flows)
        {
            if (f.group)
            {
                let merged = false;
                for (let i = queue.length - 1; i >= Math.max(0, queue.length - 40); i--)
                {
                    const q = queue[i];
                    if (q.group === f.group && q.src === f.src && q.dst === f.dst && q.cid === f.cid)
                    {
                        q.count += f.count;
                        q.size += f.size;
                        q.label = f.label;
                        merged = true;
                        break;
                    }
                }
                if (merged)
                {
                    continue;
                }
            }
            queue.push({ ...f });
        }
        if (queue.length > 1500)
        {
            queue.splice(0, queue.length - 1500);
        }
    }

    const NAMES = {
        client: "client", listener: "listening socket", stdin: "admin console", disk: "disk", main: "event loop",
        notify: "notify pipe", worker: "I/O worker", children: "exec child", selfpipe: "self-pipe", cache: "page cache",
        ring: "log ring", logfile: "access.log", kernel: "kernel",
    };

    function caption(f)
    {
        const box = document.getElementById("dcaption");
        if (!box)
        {
            return;
        }
        const who = (side) => (side === "client" && f.cid ? `client #${f.cid}` : NAMES[side] || side);
        const div = document.createElement("div");
        div.className = `cap k-${f.kind}`;
        div.innerHTML = `<b>${esc(who(f.src))}</b> → <b>${esc(who(f.dst))}</b>  ${esc(describe(f))}`;
        box.prepend(div);
        while (box.childElementCount > 4)
        {
            box.lastChild.remove();
        }
    }

    /* ------------------------------------------------------ live state */

    function lines(name, values)
    {
        const node = nodeEls[name];
        node.lines.forEach((t, i) =>
        {
            t.textContent = clip(values[i] ?? "", Math.floor((NODES[name].w - 16) / 6.1));
        });
    }

    function fdOf(s, kind)
    {
        const entry = s.fds.find((f) => f.kind === kind);
        return entry ? entry.fd : "?";
    }

    function update(s)
    {
        if (!svg)
        {
            return;
        }
        lastSnap = s;
        const st = s.stats;
        lines("listener", [`port ${s.config.port}, fd ${fdOf(s, "listener")}`, `${s.conns.length} of 64 slots in use`]);
        lines("disk", [`fd ${fdOf(s, "root")}: ${s.config.root_abs.split("/").slice(-2).join("/")}`, "openat · fstat · pread64"]);
        const ready = s.loop.ready.map(([fd]) => fd).join(", ");
        lines("main", [
            `poll() call #${s.loop.polls}`,
            `watching ${s.loop.interest.length} descriptors`,
            ready ? `last wake-up: fd ${ready}` : "last wake-up: timeout",
            `${st.requests_served ?? 0} requests served`,
            `${bytes(st.bytes_sent ?? 0)} sent`,
            `state: ${s.phase}`,
            `signals interrupted poll: ${s.loop.interrupted}`,
            `send would-block: ${st.send_would_block ?? 0}`,
        ]);
        if (s.loop.polls !== lastPolls)
        {
            lastPolls = s.loop.polls;
            pulse("main");
        }
        const w = s.worker;
        lines("worker", [`state: ${w.state}`, w.detail, `opens ${w.jobs.open} · reads ${w.jobs.read}`,
                         `log batches ${w.jobs.log}`, `jobs in use ${st.jobs_in_use ?? "?"}/${st.job_limit ?? "?"}`,
                         `tid ${s.worker_tid ?? "?"}`, "signals: all blocked"]);
        nodeEls.worker.g.dataset.state = w.state;
        lines("notify", [`read fd ${fdOf(s, "notify-pipe")}`]);
        lines("selfpipe", [`read fd ${fdOf(s, "signal-pipe")}, nonblocking`]);
        lines("stdin", ["fd 0, read by the event loop"]);
        const c = s.cache;
        const used = c.frames.filter((f) => f).length;
        lines("cache", [`${used}/${c.capacity} · hit ${c.hits} · miss ${c.misses}`]);
        buildCache(c.capacity);
        cacheCells.forEach((cell, i) =>
        {
            const f = c.frames[i];
            cell.style.fill = f ? `hsl(${hue(f.path)} 50% ${34 + Math.min(f.hits, 10) * 3}%)` : "";
        });
        for (const fl of c.flashes)
        {
            const cell = cacheCells[fl.frame];
            if (cell)
            {
                cell.classList.remove("hit", "insert", "evict", "flush");
                void cell.getBBox();
                cell.classList.add(fl.kind);
                setTimeout(() => cell.classList.remove(fl.kind), 400);
            }
        }
        const l = s.log;
        lines("ring", [`${l.pending} of ${l.capacity} slots waiting`]);
        nodeEls.ring.bar.setAttribute("width", Math.max(0, (NODES.ring.w - 20) * Math.min(1, l.pending / Math.max(1, l.capacity))));
        lines("logfile", [`${l.written} records, ${l.flushes} writes`]);
        const kids = s.children.slice(0, 5).map((k) => `${k.pid} ${clip(k.command ?? "forking", 11)} ${k.state}`);
        lines("children", kids.length ? kids : ["none yet: try exec sleep 5"]);
        lines("kernel", ["delivers signals to main"]);
        for (const slot of slots.values())
        {
            paintSlot(slot);
        }
    }

    /* ----------------------------------------------------------- clicks */

    function onClick(ev)
    {
        if (dragged)
        {
            dragged = false;
            ev.stopPropagation();
            ev.preventDefault();
            return;
        }
        const t = ev.target;
        const frame = t.closest("[data-frame]");
        if (frame)
        {
            inspect("cache", frame.dataset.frame);
            ev.stopPropagation();
            return;
        }
        const slot = t.closest(".slot");
        if (slot)
        {
            inspect("conn", slot.dataset.conn);
            ev.stopPropagation();
            return;
        }
        const node = t.closest("[data-node]");
        if (!node || !lastSnap)
        {
            return;
        }
        ev.stopPropagation();
        const s = lastSnap;
        const name = node.dataset.node;
        const fd = (kind) => fdOf(s, kind);
        switch (name)
        {
        case "main": inspect("process", ""); break;
        case "worker": inspect("worker", ""); break;
        case "cache": inspect("cache", ""); break;
        case "ring":
        case "logfile": inspect("log", ""); break;
        case "listener": inspect("fd", fd("listener")); break;
        case "notify": inspect("fd", fd("notify-pipe")); break;
        case "selfpipe": inspect("fd", fd("signal-pipe")); break;
        case "disk": inspect("fd", fd("root")); break;
        case "stdin": inspect("fd", 0); break;
        case "kernel": inspect("signal", "SIGCHLD"); break;
        case "children":
            if (s.children.length)
            {
                inspect("child", s.children[0].pid);
            }
            break;
        default: break;
        }
    }

    function setSpeed(name)
    {
        gap = SPEEDS[name] || SPEEDS.normal;
        document.querySelectorAll("[data-speed]").forEach((b) => b.classList.toggle("on", b.dataset.speed === name));
    }

    return { build, update, enqueue, setSpeed };
})();
