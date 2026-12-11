import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";
import DocRootTable from "@/components/DocRootTable";
import { useDashboard } from "@/context/DashboardContext";
export default function DocRootPage() {
    const { docRoot } = useDashboard();

    return (
        <div>
            <PageIntro
                title="Document root"
                say="Before I send traffic, I show what my server will do to each path. Safe files get 200, sketchy ones get blocked with a reason in the last column."
                detail="Same rules as my C code: I walk directories carefully and I don't follow symlinks out of the tree. I click a row to try that GET."
            />

            <Panel title="Files in the demo tree" hint="The why column is my answer if someone asks why symlink or .. doesn't work.">
                <DocRootTable items={docRoot} />
            </Panel>
        </div>
    );
}