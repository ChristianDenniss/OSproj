import type { DocRootItem } from "@/types/snapshot";
import { postRequest } from "@/api/client";

export default function DocRootTable({ items }: { items: DocRootItem[] }) {
    return (
        <div className="overflow-x-auto rounded-xl border border-border">
            <table className="w-full text-sm">
                <thead className="bg-surface-inset text-content-muted text-left">
                    <tr>
                        <th className="p-3 font-medium">HTTP</th>
                        <th className="p-3 font-medium">path</th>
                        <th className="p-3 font-medium">mode</th>
                        <th className="p-3 font-medium">why</th>
                    </tr>
                </thead>
                <tbody>
                    {items.map((it) => (
                        <tr
                            key={it.path}
                            className="border-t border-border/50 cursor-pointer hover:bg-surface-inset/80"
                            onClick={() => postRequest(`GET ${it.path}`)}
                        >
                            <td className={`p-3 font-mono ${it.status === 200 ? "text-status-success" : "text-status-danger"}`}>
                                {it.status}
                            </td>
                            <td className="p-3 font-mono">{it.path}</td>
                            <td className="p-3 font-mono text-content-secondary">{it.mode}</td>
                            <td className="p-3 text-content-muted">{it.why}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}