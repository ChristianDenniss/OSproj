function MetricRows({ rows }: { rows: [string, string][] }) {
    return (
        <table className="w-full text-sm table-fixed">
            <tbody>
                {rows.map(([k, v]) => (
                    <tr key={k} className="border-b border-border/60">
                        <td className="py-2 pr-3 text-content-muted align-top w-[45%]">{k}</td>
                        <td className="py-2 font-mono text-content break-all">{v}</td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
}

export default function MetricsTable({
    stats,
    log,
}: {
    stats: Record<string, unknown>;
    log: { pending: number; written: number; capacity: number };
}) {
    const rows: [string, string][] = [
        ["state", String(stats.state ?? "n/a")],
        ["active clients", String(stats.active_clients ?? "n/a")],
        ["requests served", String(stats.requests_served ?? "n/a")],
        ["bytes sent", String(stats.bytes_sent ?? "n/a")],
        ["I/O jobs in use", `${stats.jobs_in_use ?? "?"}/${stats.job_limit ?? "?"}`],
        ["send would-block", String(stats.send_would_block ?? "n/a")],
        ["log pending / written", `${log.pending} / ${log.written} (cap ${log.capacity})`],
        ["exec children", String(stats.children ?? "n/a")],
        ["cache hits / misses", `${stats.cache_hits ?? "?"} / ${stats.cache_misses ?? "?"}`],
        ["hit ratio", String(stats.hit_ratio ?? "n/a")],
        ["frames used", String(stats.frames_used ?? "n/a")],
        ["evictions", String(stats.cache_evictions ?? "n/a")],
        ["cache epoch", String(stats.epoch ?? "n/a")],
    ];

    const split = Math.ceil(rows.length / 2);
    const left = rows.slice(0, split);
    const right = rows.slice(split);

    return (
        <div className="grid gap-6 sm:grid-cols-2 w-full">
            <MetricRows rows={left} />
            <MetricRows rows={right} />
        </div>
    );
}