import { useEffect, useRef } from "react";
import type { ActivityKind, ActivityLine } from "@/types/snapshot";

const KIND_LABEL: Record<ActivityKind, string> = {
    admin: "admin",
    server: "server",
    http: "http",
    access: "access",
    system: "system",
};

const KIND_CLASS: Record<ActivityKind, string> = {
    admin: "text-accent",
    server: "text-content-secondary",
    http: "text-status-info",
    access: "text-content-tertiary",
    system: "text-status-warning",
};

function formatTime(ts: number) {
    return new Date(ts * 1000).toLocaleTimeString(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
    });
}

export default function ActivityLog({ lines, live }: { lines: ActivityLine[]; live: boolean }) {
    const tail = useRef<HTMLDivElement>(null);

    useEffect(() => {
        tail.current?.scrollIntoView({ block: "end" });
    }, [lines.length, lines.at(-1)?.seq]);

    return (
        <div className="rounded-xl border border-border bg-surface-inset w-full flex flex-col overflow-hidden">
            <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 text-[11px] text-content-muted">
                <span>Live feed · admin, demo HTTP, access.log, server lines</span>
                <span className={live ? "text-status-success" : "text-status-danger"}>
                    {live ? "updating" : "offline"}
                </span>
            </div>
            <div className="flex-1 min-h-[min(40rem,75vh)] max-h-[min(40rem,75vh)] overflow-y-auto p-4 font-mono text-xs space-y-1.5 leading-relaxed">
                {lines.length === 0 ? (
                    <p className="text-content-muted">Waiting for traffic or server output…</p>
                ) : null}
                {lines.map((line) => (
                    <div key={line.seq} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                        <span className="text-content-muted tabular-nums shrink-0">{formatTime(line.ts)}</span>
                        <span
                            className={`uppercase text-[10px] font-semibold tracking-wide shrink-0 w-14 ${KIND_CLASS[line.kind]}`}
                        >
                            {KIND_LABEL[line.kind]}
                        </span>
                        <span className={`min-w-0 break-all ${KIND_CLASS[line.kind]}`}>
                            {line.kind === "http" ? "→ " : ""}
                            {line.text}
                        </span>
                        {line.detail ? (
                            <span
                                className={`shrink-0 min-w-0 break-all ${
                                    line.kind === "http" ? "text-content" : "text-content-muted"
                                }`}
                            >
                                {line.kind === "http" ? "← " : "→ "}
                                {line.detail}
                            </span>
                        ) : null}
                    </div>
                ))}
                <div ref={tail} />
            </div>
        </div>
    );
}