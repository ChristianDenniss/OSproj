import ActivityLog from "@/components/ActivityLog";
import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";
import { useActivityFeed } from "@/hooks/useActivityFeed";

export default function ActivityPage() {
    const { lines, live } = useActivityFeed();

    return (
        <div>
            <PageIntro
                title="Activity"
                say="Everything I care about during the demo in one tail: admin commands, dashboard HTTP buttons, real access.log lines from the server, and anything the process prints."
                detail="This page polls on its own—no need to turn on live updates in the header. Admin console is still where I type commands."
            />
            <Panel title="Live log" hint="Newest at the bottom; auto-scrolls. Polls /api/activity only while this page is open.">
                <ActivityLog lines={lines} live={live} />
            </Panel>
        </div>
    );
}