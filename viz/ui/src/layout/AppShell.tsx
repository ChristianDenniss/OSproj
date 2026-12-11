import { NavLink, Outlet } from "react-router-dom";
import { Pause, Play } from "lucide-react";
import Button from "@troj/components/buttons/Button";
import { useDashboard } from "@/context/DashboardContext";
import { NAV } from "@/layout/nav";

export default function AppShell() {
    const { snap, offline, linkState, paused, setPaused } = useDashboard();
    const uiPort =
        typeof snap.config.ui_port === "number"
            ? snap.config.ui_port
            : Number(window.location.port) || 8090;

    return (
        <div className="min-h-screen bg-page text-content">
            <div className="fixed inset-0 bg-brand/[4%] pointer-events-none" aria-hidden />

            <header className="fixed top-0 left-0 right-0 z-50 h-14 border-b border-border bg-surface flex items-center gap-4 px-5">
                <div className="font-semibold text-content tracking-tight">webshell live</div>
                <span className="text-xs text-content-muted hidden sm:inline">:{uiPort}</span>
                <div className="flex-1" />
                <StatusStrip
                    phase={snap.phase}
                    pid={snap.pid}
                    serverPort={snap.config.port}
                    linkState={linkState}
                />
                <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setPaused((p) => !p)}
                    title={
                        paused
                            ? "Turn on live polling (Overview counters refresh every few seconds)"
                            : "Stop background snapshot polling"
                    }
                >
                    {paused ? <Play size={14} /> : <Pause size={14} />}
                    <span className="hidden sm:inline">{paused ? "live updates" : "stop polling"}</span>
                </Button>
            </header>

            <div className="flex w-full pt-14 min-h-screen">
                <aside className="hidden md:flex w-56 lg:w-60 shrink-0 flex-col border-r border-border bg-surface/80 fixed top-14 bottom-0 p-3 gap-1">
                    <p className="text-[11px] uppercase tracking-wide text-content-muted px-2 py-2">Sections</p>
                    {NAV.map((item) => (
                        <NavLink
                            key={item.to}
                            to={item.to}
                            end={item.end}
                            className={({ isActive }) =>
                                [
                                    "rounded-lg px-3 py-2.5 text-sm transition-colors",
                                    isActive
                                        ? "bg-accent/15 text-accent font-medium"
                                        : "text-content-secondary hover:bg-surface-inset hover:text-content",
                                ].join(" ")
                            }
                        >
                            <div>{item.label}</div>
                            <div className="text-[11px] text-content-muted font-normal mt-0.5 leading-snug">{item.blurb}</div>
                        </NavLink>
                    ))}
                </aside>

                <nav className="md:hidden fixed bottom-0 left-0 right-0 z-40 border-t border-border bg-surface flex overflow-x-auto gap-1 p-2 text-xs">
                    {NAV.map((item) => (
                        <NavLink
                            key={item.to}
                            to={item.to}
                            end={item.end}
                            className={({ isActive }) =>
                                `shrink-0 px-3 py-2 rounded-md ${isActive ? "bg-accent/15 text-accent" : "text-content-muted"}`
                            }
                        >
                            {item.label}
                        </NavLink>
                    ))}
                </nav>

                <main className="flex-1 w-full min-w-0 md:ml-56 lg:ml-60 px-5 sm:px-8 lg:px-10 xl:px-12 pt-8 pb-24 md:pb-10">
                    <div className="w-full max-w-[1600px]">
                        {linkState === "dead" ? <OfflineBanner uiPort={uiPort} /> : null}
                        <Outlet />
                    </div>
                </main>
            </div>
        </div>
    );
}

function OfflineBanner({ uiPort }: { uiPort: number }) {
    const origin = typeof window !== "undefined" ? window.location.origin : `http://127.0.0.1:${uiPort}`;
    return (
        <div
            className="mb-6 rounded-lg border border-status-danger/50 bg-status-danger/10 px-4 py-3 text-sm text-status-danger leading-relaxed"
            role="alert"
        >
            <p className="font-medium">Live-view dashboard: cannot reach {origin}/api/*.</p>
            <p className="mt-2 text-status-danger/90">
                From the project root, run <code className="font-mono text-xs">make live</code>, then open{" "}
                <code className="font-mono text-xs">
                    http://127.0.0.1:{uiPort}/
                </code>{" "}
                in this tab. Static files alone, or{" "}
                <code className="font-mono text-xs">vite preview</code> without{" "}
                <code className="font-mono text-xs">python3 viz/run.py</code>, do not serve{" "}
                <code className="font-mono text-xs">/api</code>.
            </p>
            <p className="mt-2 text-status-danger/80 text-xs">
                Port forwarding (e.g. 8091 → 8090) must include API routes to the process running{" "}
                <code className="font-mono text-xs">viz/run.py</code>.
            </p>
        </div>
    );
}

function StatusStrip({
    phase,
    pid,
    serverPort,
    linkState,
}: {
    phase: string;
    pid: number | null;
    serverPort: number;
    linkState: "unknown" | "live" | "dead";
}) {
    return (
        <div className="flex items-center gap-3 text-xs text-content-muted flex-wrap justify-end">
            {linkState === "unknown" ? (
                <span className="text-content-muted">connecting…</span>
            ) : linkState === "dead" ? (
                <span className="text-status-danger font-semibold">no API</span>
            ) : (
                <>
                    <span className="uppercase font-semibold text-accent">{phase}</span>
                    <span>
                        pid <b className="text-content">{pid ?? "?"}</b>
                    </span>
                    <span title="webshell HTTP port, not webshell live">
                        server <b className="text-content">:{serverPort}</b>
                    </span>
                </>
            )}
        </div>
    );
}
