import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronUp, Copy } from "lucide-react";
import Button from "@troj/components/buttons/Button";
import { trafficManual } from "@/data/trafficManual";
import { postRequest } from "@/api/client";

type Props = {
    label: string;
    kind: string;
    port: number;
    variant: "secondary" | "accent" | "danger";
};

export default function TrafficScenario({ label, kind, port, variant }: Props) {
    const [open, setOpen] = useState(false);
    const manual = trafficManual(kind, port);

    const copy = (text: string) => {
        void navigator.clipboard.writeText(text);
    };

    return (
        <div className="rounded-lg border border-border bg-surface-inset/50 overflow-hidden">
            <div className="flex gap-1 p-1.5">
                <Button size="sm" variant={variant} className="flex-1 justify-start text-left" onClick={() => postRequest(kind)}>
                    {label}
                </Button>
                <Button
                    size="sm"
                    variant="ghost"
                    className="shrink-0 px-2"
                    aria-expanded={open}
                    aria-label={open ? "Hide curl and Postman" : "Show curl and Postman"}
                    onClick={() => setOpen((v) => !v)}
                >
                    {open ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                </Button>
            </div>

            {open ? (
                <div className="border-t border-border px-3 py-3 space-y-3 text-xs bg-surface">
                    <p className="text-content-muted">
                        Targets webshell on <span className="font-mono text-content">127.0.0.1:{port}</span> (not webshell live).
                    </p>

                    <ManualBlock
                        title="curl"
                        onCopy={() => copy(manual.curl)}
                        body={
                            <pre className="font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-all text-content-secondary">
                                {manual.curl}
                            </pre>
                        }
                    />

                    <div className="rounded-md border border-border bg-surface-inset p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-content">Postman</span>
                            <Button size="xs" variant="secondary" onClick={() => copy(formatPostman(manual))}>
                                <Copy size={12} /> copy steps
                            </Button>
                        </div>
                        <ul className="space-y-1 text-content-secondary list-none m-0 p-0">
                            <li>
                                <span className="text-content-muted">Method:</span>{" "}
                                <span className="font-mono">{manual.postman.method}</span>
                            </li>
                            <li>
                                <span className="text-content-muted">URL:</span>{" "}
                                <span className="font-mono break-all">{manual.postman.url}</span>
                            </li>
                            {manual.postman.headers.length ? (
                                <li>
                                    <span className="text-content-muted">Headers:</span>
                                    <ul className="mt-1 font-mono pl-0 list-none">
                                        {manual.postman.headers.map((hdr) => (
                                            <li key={hdr.key}>
                                                {hdr.key}: {hdr.value}
                                            </li>
                                        ))}
                                    </ul>
                                </li>
                            ) : null}
                            {manual.postman.note ? (
                                <li className="text-content-muted leading-relaxed pt-1">{manual.postman.note}</li>
                            ) : null}
                        </ul>
                    </div>

                    {manual.note ? <p className="text-content-muted leading-relaxed">{manual.note}</p> : null}
                </div>
            ) : null}
        </div>
    );
}

function ManualBlock({ title, body, onCopy }: { title: string; body: ReactNode; onCopy: () => void }) {
    return (
        <div className="rounded-md border border-border bg-surface-inset p-3">
            <div className="flex items-center justify-between gap-2 mb-2">
                <span className="font-medium text-content capitalize">{title}</span>
                <Button size="xs" variant="secondary" onClick={onCopy}>
                    <Copy size={12} /> copy
                </Button>
            </div>
            {body}
        </div>
    );
}

function formatPostman(m: ReturnType<typeof trafficManual>): string {
    const lines = [
        `Method: ${m.postman.method}`,
        `URL: ${m.postman.url}`,
        ...m.postman.headers.map((h) => `Header: ${h.key}: ${h.value}`),
        m.postman.note ?? "",
    ].filter(Boolean);
    return lines.join("\n");
}