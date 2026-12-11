import type { ReactNode } from "react";
import SectionHeader from "@troj/components/misc/SectionHeader";

interface Props {
    title: string;
    hint?: string;
    children: ReactNode;
    className?: string;
    id?: string;
}

export default function Panel({ title, hint, children, className = "", id }: Props) {
    return (
        <section
            id={id}
            className={`rounded-xl border border-border bg-surface-raised shadow-sm p-4 min-w-0 ${className}`}
        >
            <div className="mb-3">
                <h2 className="text-sm font-semibold text-content">{title}</h2>
                {hint ? <p className="text-xs text-content-muted mt-1">{hint}</p> : null}
            </div>
            {children}
        </section>
    );
}

export function SubLabel({ children }: { children: ReactNode }) {
    return <SectionHeader>{children}</SectionHeader>;
}