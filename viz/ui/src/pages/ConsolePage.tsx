import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";
import { ConsoleTerminal, QuickCommands } from "@/components/ConsolePanel";
import { useDashboard } from "@/context/DashboardContext";

export default function ConsolePage() {
    const { snap } = useDashboard();

    return (
        <div>
            <PageIntro
                title="Admin console"
                say="Whatever I type here goes straight into the server, same as the terminal where I run webshell. I start with topics or status when the class is watching."
                detail="Output below is mirrored from the real process stdout/stderr."
            />
            <Panel
                title="Server log + input"
                hint="Sent commands appear as &gt; lines in the log; quick buttons below send the same strings to stdin."
            >
                <ConsoleTerminal lines={snap.console} />
                <QuickCommands />
            </Panel>
        </div>
    );
}