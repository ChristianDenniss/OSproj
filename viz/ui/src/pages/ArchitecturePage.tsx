import ArchReference from "@/components/ArchReference";
import Panel from "@/components/Panel";
import PageIntro from "@/components/PageIntro";

export default function ArchitecturePage() {
    return (
        <div>
            <PageIntro
                title="Architecture"
                say="I walk these tabs the way we talk in OS: process vs threads, blocked on I/O, graceful shutdown vs forced, zombies and reaping. Its my script, not a formal spec."
                detail="Names like DRAINING in code mean graceful shutdown in progress (finish active work, then exit)."
            />
            <Panel title="Talk track by topic" hint="Wording matches our midterm glossary; gray line is extra detail if someone pushes.">
                <ArchReference />
            </Panel>
        </div>
    );
}