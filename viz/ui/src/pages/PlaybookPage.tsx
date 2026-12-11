import { useNavigate } from "react-router-dom";
import Button from "@troj/components/buttons/Button";
import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";
import { FEATURES, PLAYBOOK, type PlayStep } from "@/data/demo";
import { useDashboard } from "@/context/DashboardContext";
import { postCommand, postRequest } from "@/api/client";

export default function PlaybookPage() {
    const navigate = useNavigate();
    const { snap, manualChecks, toggleFeature } = useDashboard();

    const featureDone = (f: (typeof FEATURES)[number]) => {
        if (manualChecks.has(f.id)) {
            return true;
        }
        return f.auto ? f.auto(snap) : false;
    };

    const runStep = (step: PlayStep, mode: "traffic" | "admin" | "open") => {
        if (mode === "open" && step.route) {
            navigate(step.route);
            return;
        }
        if (mode === "traffic") {
            if (step.request) {
                void postRequest(step.request);
            }
            if (step.request2) {
                void postRequest(step.request2);
            }
        }
        if (mode === "admin") {
            if (step.command) {
                void postCommand(step.command);
            }
            if (step.command2) {
                void postCommand(step.command2);
            }
        }
    };

    return (
        <div>
            <PageIntro
                title="Live demo"
                say="This is the order I present in, no slides, just these pages. The checklist matches what I see when I type topics in the admin console."
                detail="Same numbering as admin topics (0–11). I click a row when I've covered it; some turn green from live stats."
            />

            <div className="grid xl:grid-cols-2 gap-6 items-start">
            <Panel title="What I need to show" hint="Every bullet I need to hit and where I point on screen.">
                <div className="grid sm:grid-cols-2 gap-2">
                    {FEATURES.map((f) => {
                        const done = f.manual ? manualChecks.has(f.id) : featureDone(f);
                        return (
                            <button
                                key={f.id}
                                type="button"
                                onClick={() => toggleFeature(f.id)}
                                className={`w-full text-left rounded-lg border px-4 py-3 transition-colors ${
                                    done ? "border-status-success/40 bg-status-success/10" : "border-border bg-surface-inset"
                                }`}
                            >
                                <div className="font-medium text-content">{f.label}</div>
                                <div className="text-xs text-content-muted mt-1">{f.where}</div>
                            </button>
                        );
                    })}
                </div>
            </Panel>

            <Panel title="My talk track" hint="I read the blurb, then open page, run traffic, or fire an admin cmd.">
                <ol className="space-y-4 list-none p-0 m-0">
                    {PLAYBOOK.map((step, i) => (
                        <li key={step.title} className="rounded-xl border border-border bg-surface-inset p-4">
                            <div className="flex flex-wrap items-start justify-between gap-3">
                                <div>
                                    <span className="text-accent font-bold mr-2">{i + 1}.</span>
                                    <span className="font-semibold text-content">{step.title}</span>
                                    <p className="text-sm text-content-secondary mt-2 leading-relaxed">{step.text}</p>
                                </div>
                                <div className="flex flex-wrap gap-2">
                                    {step.route ? (
                                        <Button size="xs" variant="secondary" onClick={() => runStep(step, "open")}>
                                            open page
                                        </Button>
                                    ) : null}
                                    {step.request || step.request2 ? (
                                        <Button size="xs" variant="accent" onClick={() => runStep(step, "traffic")}>
                                            run traffic
                                        </Button>
                                    ) : null}
                                    {step.command || step.command2 ? (
                                        <Button size="xs" variant="outline" onClick={() => runStep(step, "admin")}>
                                            admin cmd
                                        </Button>
                                    ) : null}
                                </div>
                            </div>
                        </li>
                    ))}
                </ol>
            </Panel>
            </div>
        </div>
    );
}