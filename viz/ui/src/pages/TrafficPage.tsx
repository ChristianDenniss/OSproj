import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";
import TrafficScenario from "@/components/TrafficScenario";
import { TRY } from "@/data/demo";
import { useDashboard } from "@/context/DashboardContext";

const CONCURRENCY = new Set(["keepalive", "pipeline", "burst", "slow", "idle"]);

export default function TrafficPage() {
    const { snap } = useDashboard();
    const demoRoot = Boolean(snap.config.demo_root);
    const port = snap.config.port;
    const cases = TRY.filter(([, , , needsDemo]) => demoRoot || !needsDemo);

    const happy = cases.filter(([, kind, bad]) => !bad && !CONCURRENCY.has(kind));
    const concurrency = cases.filter(([, kind]) => CONCURRENCY.has(kind));
    const security = cases.filter(([, , bad]) => bad);

    return (
        <div>
            <PageIntro
                title="Demo traffic"
                say="These buttons are me pretending to be a browser. They open real TCP connections to the webshell HTTP port (8088 by default). I say what I expect before each click."
                detail="Responses show up on Activity (and access.log). I expand the chevron on any button for curl or Postman so I can replay the same test outside the UI."
            />

            <div className="flex flex-col gap-6">
                <Panel title="Normal requests" hint="I say: here's a GET, here's HEAD, here's a file in a subfolder.">
                    <ScenarioList items={happy} port={port} variant="secondary" />
                </Panel>

                <Panel title="Stressy stuff" hint="I explain I'm still one thread: lots of clients, pipelining, or a client that reads slowly.">
                    <ScenarioList items={concurrency} port={port} variant="accent" />
                </Panel>

                <Panel title="Things I reject" hint="I show these fail safely: traversal, encoded dots, symlink escape, weird files, POST.">
                    <ScenarioList items={security} port={port} variant="danger" />
                </Panel>
            </div>
        </div>
    );
}

function ScenarioList({
    items,
    port,
    variant,
}: {
    items: (typeof TRY)[number][];
    port: number;
    variant: "secondary" | "accent" | "danger";
}) {
    return (
        <div className="flex flex-col gap-2">
            {items.map(([label, kind]) => (
                <TrafficScenario key={kind} label={label} kind={kind} port={port} variant={variant} />
            ))}
        </div>
    );
}