import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, Database, Radio } from "lucide-react";
import StatCard from "@troj/components/misc/StatCard";
import Panel from "@/components/Panel";
import MetricsTable from "@/components/MetricsTable";
import PageIntro from "@/components/PageIntro";
import { fetchInspect } from "@/api/client";
import { useDashboard } from "@/context/DashboardContext";
import type { InspectPayload } from "@/types/snapshot";
import { bytes } from "@/utils/format";

export default function OverviewPage() {
    const { snap } = useDashboard();
    const st = snap.stats;
    const [about, setAbout] = useState<InspectPayload | null>(null);

    useEffect(() => {
        void fetchInspect("process", "").then(setAbout);
    }, []);

    return (
        <div>
            <PageIntro
                title="Overview"
                say="This is my scoreboard while I talk. Numbers refresh when I send admin commands or demo traffic, or when I turn on live updates in the header."
                detail="Background polling is off by default so the browser stays quiet; use live updates during the presentation if I want auto-refresh."
            />

            {snap.phase === "stopped" ? (
                <div className="mb-6 rounded-lg border border-status-danger/40 bg-status-danger/10 text-status-danger px-4 py-3 text-sm">
                    Webshell process stopped. Check{" "}
                    <Link to="/console" className="underline font-medium">Admin console</Link> or{" "}
                    <Link to="/activity" className="underline font-medium">Activity</Link> for final output.
                </div>
            ) : null}

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-8">
                <StatCard label="Requests served" value={Number(st.requests_served ?? 0)} icon={<Activity size={14} />} />
                <StatCard label="Bytes sent" value={bytes(Number(st.bytes_sent ?? 0))} icon={<Radio size={14} />} variant="running" />
                <StatCard label="Cache hit ratio" value={String(st.hit_ratio ?? "n/a")} icon={<Database size={14} />} variant="cached" />
                <StatCard label="EAGAIN on send" value={Number(st.send_would_block ?? 0)} icon={<Activity size={14} />} variant="warning" />
            </div>

            <div className="flex flex-col gap-6">
                <Panel title="All the counters" hint="Parsed from admin status; updates after traffic/commands or when live updates is on.">
                    <MetricsTable stats={st} log={snap.log} />
                </Panel>

                {about ? (
                    <Panel title="What’s running" hint="Process, PID, and document root for this run.">
                        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-x-8 gap-y-4">
                            {about.sections.map((sec) => (
                                <AboutBlock key={sec.title} sec={sec} />
                            ))}
                        </div>
                    </Panel>
                ) : null}
            </div>
        </div>
    );
}

function AboutBlock({ sec }: { sec: InspectPayload["sections"][number] }) {
    return (
        <div className="mb-4 last:mb-0">
            <h3 className="text-sm font-medium text-content mb-1">{sec.title}</h3>
            {sec.text ? <p className="text-sm text-content-secondary">{sec.text}</p> : null}
            {sec.rows ? (
                <ul className="mt-2 text-sm space-y-1">
                    {sec.rows.map(([k, v]) => (
                        <li key={k}>
                            <span className="text-content-muted">{k}:</span> {v}
                        </li>
                    ))}
                </ul>
            ) : null}
        </div>
    );
}
