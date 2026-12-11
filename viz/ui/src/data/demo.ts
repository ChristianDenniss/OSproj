import type { Snapshot } from "@/types/snapshot";

export const TRY = [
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
    ["GET /link_to_secret.txt", "GET /link_to_secret.txt", true, true],
    ["GET /pipe.fifo", "GET /pipe.fifo", true, true],
    ["POST /", "POST /", true, false],
] as const;

export const QUICK = [
    "topics",
    "status",
    "cache stats",
    "cache flush",
    "exec sleep 5",
    "exec ls -l /proc/self/fd",
    "help",
    "shutdown",
] as const;

/** Hover text on Admin console quick buttons (exact stdin line sent on click). */
export const QUICK_TIPS: Record<(typeof QUICK)[number], string> = {
    topics: "Sends: topics — prints the 0–11 presentation outline to stdout (same order as the live demo checklist).",
    status:
        "Sends: status — two [status] lines: uptime, active_clients, requests_served, bytes_sent; then state (running/draining), io_jobs, log ring pending/written, exec children, send_would_block.",
    "cache stats":
        "Sends: cache stats — [cache] hits, misses, hit_ratio, frames_used/capacity, evictions, epoch, frame_size.",
    "cache flush": "Sends: cache flush — drops all cached pages and bumps cache epoch (next reads miss).",
    "exec sleep 5":
        "Sends: exec sleep 5 — forks a child running sleep 5; server keeps accepting (SIGCHLD + waitpid WNOHANG reaps it).",
    "exec ls -l /proc/self/fd":
        "Sends: exec ls -l /proc/self/fd — lists this process's open FDs after exec (client sockets not inherited; close-on-exec).",
    help: "Sends: help — lists admin verbs: status, cache stats|flush, exec, topics, shutdown.",
    shutdown:
        "Sends: shutdown — graceful stop: no new accepts, drain active connections (deadline), flush log, reap children, join worker.",
};

type Feature = {
    id: string;
    label: string;
    where: string;
    manual?: boolean;
    auto?: (s: Snapshot) => boolean;
};

/** Matches admin `topics` numbering (0 = OS view, 1–11 = checklist). */
export const FEATURES: Feature[] = [
    {
        id: "osmodel",
        label: "0. Process & threads (OS view)",
        where: "Architecture tab: one PID, two threads, shared job rings, mutex critical sections.",
        manual: true,
    },
    {
        id: "http",
        label: "1. HTTP/1.1 GET and HEAD",
        where: "I click GET / and point at requests served ticking up.",
        auto: (s) => Number(s.stats.requests_served ?? 0) > 0,
    },
    {
        id: "cache",
        label: "2. Page cache (4 KiB frames, LRU)",
        where: "I hit the same file twice; cache stats shows hits after the first miss.",
        auto: (s) => Number(s.stats.cache_hits ?? 0) + Number(s.stats.cache_misses ?? 0) > 0,
    },
    {
        id: "partial",
        label: "3. Non-blocking I/O (EAGAIN)",
        where: "Slow reader: I say send() returned EAGAIN and send_would_block moves (blocked on socket I/O).",
        auto: (s) => Number(s.stats.send_would_block ?? 0) > 0,
    },
    {
        id: "logring",
        label: "4. Bounded access-log ring",
        where: "status log_pending / log_written: fixed ring buffer, not malloc per request.",
        auto: (s) => s.log.written > 0,
    },
    {
        id: "admin",
        label: "5. Admin while serving",
        where: "I type topics or status; poll loop keeps accepting work (concurrency with admin).",
        auto: (s) => s.console.length > 2,
    },
    {
        id: "exec",
        label: "6. exec + reap (no zombies)",
        where: "exec sleep 5; SIGCHLD and waitpid reap so I dont leave zombie processes.",
        auto: (s) => Number(s.stats.children ?? 0) > 0,
    },
    {
        id: "traversal",
        label: "7a. Security: traversal",
        where: "GET /../secret → 403; openat walk stays inside docroot.",
        manual: true,
    },
    {
        id: "symlink",
        label: "7b. Security: symlinks / FIFO",
        where: "Document root table: link_to_secret and pipe.fifo refused (O_NOFOLLOW).",
        manual: true,
    },
    {
        id: "concurrency",
        label: "8. Concurrency (not parallelism)",
        where: "Burst traffic: many clients interleaved on one poll loop, not a thread per client.",
        manual: true,
    },
    {
        id: "drain",
        label: "9. Graceful shutdown vs forced",
        where: "shutdown last: DRAINING phase, reap children; deadline → forced abort (SIGKILL on kids if needed).",
        auto: (s) => s.phase === "draining" || s.phase === "stopped",
    },
    {
        id: "https",
        label: "10. HTTPS (future only)",
        where: "Architecture tab: TLS terminator or library; this build is plain HTTP.",
        manual: true,
    },
    {
        id: "sanitize",
        label: "11. ASan/UBSan build",
        where: "README: make with ASan/UBSan (same sources, checked build).",
        manual: true,
    },
];

export type PlayStep = {
    title: string;
    text: string;
    route?: string;
    request?: string;
    request2?: string;
    command?: string;
    command2?: string;
};

export const PLAYBOOK: PlayStep[] = [
    {
        title: "Set the story",
        text: "I open Architecture and say one process, two threads, shared-memory job rings with mutexes; then I click the tabs in course vocab instead of dumping everything at once.",
        route: "/architecture",
    },
    {
        title: "Prove it serves",
        text: "I hit GET /, turn to Overview and say the request counter moved, then I peek at Admin console for the log line.",
        request: "GET /",
        route: "/",
    },
    {
        title: "Show the cache",
        text: "I run cache stats, fetch logo.png twice, and say the second read should hit my 4 KB frames. I can cache flush to reset.",
        command: "cache stats",
        request2: "GET /logo.png",
        route: "/console",
    },
    {
        title: "Security",
        text: "I fire a traversal request and walk Document root: I explain why that path never becomes an open() outside www.",
        request: "GET /../secret.txt",
        route: "/docroot",
    },
    {
        title: "Many clients at once",
        text: "On Demo traffic I hit burst and say thats concurrency (many clients interleaved), not parallelism (I still have one main thread on the poll loop).",
        request: "burst",
        route: "/traffic",
    },
    {
        title: "Back-pressure",
        text: "I run slow reader on the 8 MB file, point at EAGAIN on send in Overview, and run status if someone wants the raw counters.",
        request: "slow",
        command2: "status",
        route: "/traffic",
    },
    {
        title: "Admin tricks",
        text: "I type topics for the same outline as this page; exec sleep shows I can shell out without blocking accepts.",
        command: "exec sleep 6",
        route: "/console",
    },
    {
        title: "HTTPS (future)",
        text: "I say plainly: today it's HTTP only. The HTTPS tab is how I would extend it (reverse proxy or mbedTLS), not something I hand-coded.",
        route: "/architecture",
    },
    {
        title: "Clean exit",
        text: "I hit shutdown last. I narrate graceful shutdown (DRAINING in the UI), then stopped; I mention reaping any exec children so I dont leave zombies.",
        command: "shutdown",
        route: "/console",
    },
];