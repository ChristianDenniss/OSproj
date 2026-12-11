import type { ReactNode } from "react";

type Props = {
    title: string;
    /** How I explain this page out loud during the demo. */
    say: string;
    /** Optional finer detail (commands, field names), shown quieter below. */
    detail?: ReactNode;
};

export default function PageIntro({ title, say, detail }: Props) {
    return (
        <div className="mb-8">
            <h1 className="text-xl font-semibold text-content mb-2">{title}</h1>
            <p className="text-sm text-content leading-relaxed max-w-4xl lg:max-w-none">{say}</p>
            {detail ? (
                <p className="text-sm text-content-muted mt-2 leading-relaxed max-w-4xl lg:max-w-none">{detail}</p>
            ) : null}
        </div>
    );
}