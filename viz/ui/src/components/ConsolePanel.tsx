import { useEffect, useRef } from "react";
import Button from "@troj/components/buttons/Button";
import { postCommand } from "@/api/client";
import { QUICK, QUICK_TIPS } from "@/data/demo";
import { useDashboard } from "@/context/DashboardContext";

type ConsoleLine = { seq: number; text: string; source?: string };

function ConsoleOutput({ lines }: { lines: ConsoleLine[] }) {
    const tail = useRef<HTMLDivElement>(null);

    useEffect(() => {
        tail.current?.scrollIntoView({ block: "end" });
    }, [lines.length, lines.at(-1)?.seq]);

    return (
        <div className="flex-1 min-h-[12rem] max-h-[min(32rem,60vh)] overflow-y-auto p-4 font-mono text-xs space-y-1 leading-relaxed">
            {lines.length === 0 ? <p className="text-content-muted">Waiting for server output…</p> : null}
            {lines.map((line) => {
                const isCmd = line.source === "ui";
                return (
                    <div
                        key={line.seq}
                        className={isCmd ? "text-accent" : "text-content-secondary"}
                    >
                        {isCmd && !line.text.startsWith(">") ? `> ${line.text}` : line.text}
                    </div>
                );
            })}
            <div ref={tail} />
        </div>
    );
}

/** Scrollback plus an input line pinned to the bottom of the same frame (like a terminal). */
export function ConsoleTerminal({ lines }: { lines: ConsoleLine[] }) {
    const { offline } = useDashboard();

    return (
        <div className="rounded-xl border border-border bg-surface-inset w-full flex flex-col overflow-hidden">
            <ConsoleOutput lines={lines} />
            <form
                className="flex items-center gap-2 border-t border-border bg-surface px-3 py-2.5"
                onSubmit={(e) => {
                    e.preventDefault();
                    const fd = new FormData(e.currentTarget);
                    const text = String(fd.get("cmd") ?? "").trim();
                    if (text) {
                        void postCommand(text);
                    }
                    e.currentTarget.reset();
                }}
            >
                <span className="font-mono text-xs text-content-muted shrink-0 select-none" aria-hidden>
                    &gt;
                </span>
                <input
                    name="cmd"
                    className="min-w-0 flex-1 bg-transparent text-xs font-mono text-content outline-none placeholder:text-content-muted"
                    placeholder="cache stats"
                    autoComplete="off"
                    disabled={offline}
                    spellCheck={false}
                />
                <Button type="submit" size="xs" disabled={offline}>
                    send
                </Button>
            </form>
        </div>
    );
}

export function QuickCommands() {
    const { offline } = useDashboard();
    return (
        <div className="flex flex-wrap gap-2 mt-4">
            {QUICK.map((q) => (
                <Button
                    key={q}
                    type="button"
                    size="xs"
                    variant="secondary"
                    disabled={offline}
                    title={QUICK_TIPS[q]}
                    onClick={() => void postCommand(q)}
                >
                    {q}
                </Button>
            ))}
        </div>
    );
}