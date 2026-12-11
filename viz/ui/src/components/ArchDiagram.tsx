import type { ReactNode } from "react";
import type React from "react";

type DiagramId = "threads" | "fsm" | "lifecycle" | "signals" | "https";

const LABELS: Record<DiagramId, string> = {
    threads: "One process, two threads, shared job rings",
    fsm: "Per-connection HTTP state machine",
    lifecycle: "Server lifecycle on shutdown",
    signals: "Signals, pipe wake-up, child reaping",
    https: "Plain HTTP today; TLS in front later",
};

function DiagramFrame({ title, children }: { title: string; children: ReactNode }) {
    return (
        <figure className="arch-diagram rounded-lg border border-border-strong bg-surface-elevated p-3 mb-4 lg:mb-0 shadow-sm">
            <figcaption className="text-[11px] font-medium text-content-secondary mb-2">{title}</figcaption>
            <div className="w-full overflow-x-auto">{children}</div>
        </figure>
    );
}

function Svg({ label, children }: { label: string; children: ReactNode }) {
    return (
        <svg
            viewBox="0 0 520 200"
            className="w-full min-w-[280px] max-h-[220px]"
            role="img"
            aria-label={label}
        >
            {children}
        </svg>
    );
}

function ThreadsDiagram() {
    return (
        <Svg label={LABELS.threads}>
            <rect x="8" y="12" width="504" height="176" rx="8" className="arch-box-shell" />
            <text x="260" y="30" textAnchor="middle" style={{ fontSize: 11, fontWeight: 600 }}>
                webshell process (one PID)
            </text>
            <rect x="24" y="44" width="220" height="124" rx="6" className="arch-box" />
            <text x="134" y="62" textAnchor="middle" style={{ fontWeight: 600 }}>
                main thread
            </text>
            <text x="134" y="78" textAnchor="middle">
                poll() · HTTP · client FDs
            </text>
            <text x="134" y="94" textAnchor="middle">
                page cache owner
            </text>
            <rect x="276" y="44" width="220" height="124" rx="6" className="arch-box" />
            <text x="386" y="62" textAnchor="middle" style={{ fontWeight: 600 }}>
                I/O worker thread
            </text>
            <text x="386" y="78" textAnchor="middle">
                openat / read jobs
            </text>
            <text x="386" y="94" textAnchor="middle">
                no client sockets
            </text>
            <rect x="168" y="108" width="184" height="44" rx="4" className="arch-box arch-box-dashed" />
            <text x="260" y="128" textAnchor="middle">
                job rings + mutexes
            </text>
            <text x="260" y="142" textAnchor="middle" className="arch-muted">
                shared memory
            </text>
            <path d="M 244 100 L 168 120" className="arch-line" markerEnd="url(#arrow-threads)" />
            <path d="M 276 120 L 352 100" className="arch-line" markerEnd="url(#arrow-threads)" />
            <defs>
                <marker id="arrow-threads" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L6,3 z" className="arch-marker" />
                </marker>
            </defs>
        </Svg>
    );
}

function FsmDiagram() {
    const states = [
        { x: 8, label: "READING_REQ" },
        { x: 108, label: "WAIT_FILE" },
        { x: 208, label: "SENDING_HDR" },
        { x: 318, label: "WAIT_PAGE" },
        { x: 418, label: "SENDING_BODY" },
    ];
    return (
        <Svg label={LABELS.fsm}>
            {states.map((s) => (
                <g key={s.label}>
                    <rect x={s.x} y="72" width="92" height="36" rx="5" className="arch-box" />
                    <text x={s.x + 46} y="94" textAnchor="middle">
                        {s.label}
                    </text>
                </g>
            ))}
            <path
                d="M 100 90 H 108 M 200 90 H 208 M 300 90 H 318 M 410 90 H 418"
                className="arch-line"
                markerEnd="url(#arrow-fsm)"
            />
            <path
                d="M 463 108 L 463 150 L 54 150 L 54 108"
                className="arch-line-muted arch-line-muted-dashed"
            />
            <text x="260" y="168" textAnchor="middle" className="arch-muted">
                keep-alive → READING_REQ · else close
            </text>
            <path d="M 363 72 L 388 52 L 413 72" className="arch-line-muted" />
            <text x="388" y="46" textAnchor="middle" className="arch-muted" style={{ fontSize: 9 }}>
                EAGAIN → blocked until POLLOUT
            </text>
            <defs>
                <marker id="arrow-fsm" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L6,3 z" className="arch-marker" />
                </marker>
            </defs>
        </Svg>
    );
}

function LifecycleDiagram() {
    return (
        <Svg label={LABELS.lifecycle}>
            <rect x="24" y="70" width="100" height="44" rx="6" className="arch-box" />
            <text x="74" y="92" textAnchor="middle" style={{ fontWeight: 600 }}>
                RUNNING
            </text>
            <text x="74" y="106" textAnchor="middle">
                accept clients
            </text>
            <rect x="200" y="70" width="100" height="44" rx="6" className="arch-box" />
            <text x="250" y="92" textAnchor="middle" style={{ fontWeight: 600 }}>
                DRAINING
            </text>
            <text x="250" y="106" textAnchor="middle">
                finish active
            </text>
            <rect x="376" y="70" width="100" height="44" rx="6" className="arch-box" />
            <text x="426" y="92" textAnchor="middle" style={{ fontWeight: 600 }}>
                exit
            </text>
            <path d="M 124 92 H 200 M 300 92 H 376" className="arch-line" markerEnd="url(#arrow-life)" />
            <text x="162" y="58" textAnchor="middle" style={{ fontSize: 9 }}>
                SIGTERM / shutdown
            </text>
            <rect x="168" y="130" width="184" height="40" rx="5" className="arch-box arch-box-dashed" />
            <text x="260" y="148" textAnchor="middle">
                forced path if deadline
            </text>
            <text x="260" y="162" textAnchor="middle" className="arch-muted">
                SIGKILL-style on children · abort clients
            </text>
            <path d="M 250 114 L 250 130" className="arch-line-muted arch-line-muted-dashed" />
            <defs>
                <marker id="arrow-life" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L6,3 z" className="arch-marker" />
                </marker>
            </defs>
        </Svg>
    );
}

function SignalsDiagram() {
    return (
        <Svg label={LABELS.signals}>
            <rect x="16" y="40" width="140" height="56" rx="6" className="arch-box" />
            <text x="86" y="62" textAnchor="middle" style={{ fontWeight: 600 }}>
                OS / user
            </text>
            <text x="86" y="78" textAnchor="middle">
                SIGINT · SIGTERM
            </text>
            <rect x="188" y="28" width="120" height="40" rx="5" className="arch-box" />
            <text x="248" y="52" textAnchor="middle">
                signal handler
            </text>
            <rect x="188" y="82" width="120" height="40" rx="5" className="arch-box arch-box-dashed" />
            <text x="248" y="106" textAnchor="middle">
                wake pipe (byte)
            </text>
            <rect x="340" y="55" width="160" height="70" rx="6" className="arch-box" />
            <text x="420" y="78" textAnchor="middle" style={{ fontWeight: 600 }}>
                main thread
            </text>
            <text x="420" y="94" textAnchor="middle">
                poll() sees pipe
            </text>
            <text x="420" y="110" textAnchor="middle">
                graceful shutdown
            </text>
            <path d="M 156 68 H 188" className="arch-line" />
            <path d="M 248 68 V 82" className="arch-line" />
            <path d="M 308 102 H 340" className="arch-line" markerEnd="url(#arrow-sig)" />
            <text x="86" y="128" textAnchor="middle" className="arch-muted">
                SIGPIPE ignored
            </text>
            <rect x="16" y="138" width="200" height="48" rx="5" className="arch-box" />
            <text x="116" y="158" textAnchor="middle">
                SIGCHLD → waitpid(WNOHANG)
            </text>
            <text x="116" y="174" textAnchor="middle" className="arch-muted">
                reap exec children (no zombies)
            </text>
            <defs>
                <marker id="arrow-sig" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L6,3 z" className="arch-marker" />
                </marker>
            </defs>
        </Svg>
    );
}

function HttpsDiagram() {
    return (
        <Svg label={LABELS.https}>
            <rect x="16" y="72" width="72" height="44" rx="6" className="arch-box" />
            <text x="52" y="98" textAnchor="middle">
                client
            </text>
            <rect x="120" y="62" width="120" height="64" rx="6" className="arch-box arch-box-dashed" />
            <text x="180" y="88" textAnchor="middle">
                TLS terminator
            </text>
            <text x="180" y="104" textAnchor="middle" className="arch-muted">
                nginx / Caddy
            </text>
            <text x="180" y="118" textAnchor="middle" className="arch-accent" style={{ fontSize: 9 }}>
                future
            </text>
            <rect x="280" y="72" width="100" height="44" rx="6" className="arch-box" />
            <text x="330" y="94" textAnchor="middle" style={{ fontWeight: 600 }}>
                webshell
            </text>
            <text x="330" y="108" textAnchor="middle">
                plain HTTP
            </text>
            <path d="M 88 94 H 120 M 240 94 H 280" className="arch-line-muted arch-line-muted-dashed" />
            <path d="M 88 94 H 280" className="arch-line" markerEnd="url(#arrow-https)" />
            <text x="184" y="52" textAnchor="middle" style={{ fontSize: 10 }}>
                today: client → :8088 HTTP
            </text>
            <text x="184" y="168" textAnchor="middle" className="arch-muted">
                submission stays user-mode HTTP on unprivileged port
            </text>
            <defs>
                <marker id="arrow-https" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                    <path d="M0,0 L0,6 L6,3 z" className="arch-marker" />
                </marker>
            </defs>
        </Svg>
    );
}

const DIAGRAMS: Record<DiagramId, () => React.ReactElement> = {
    threads: ThreadsDiagram,
    fsm: FsmDiagram,
    lifecycle: LifecycleDiagram,
    signals: SignalsDiagram,
    https: HttpsDiagram,
};

export default function ArchDiagram({ id }: { id: DiagramId }) {
    const Inner = DIAGRAMS[id];
    return (
        <DiagramFrame title={LABELS[id]}>
            <Inner />
        </DiagramFrame>
    );
}