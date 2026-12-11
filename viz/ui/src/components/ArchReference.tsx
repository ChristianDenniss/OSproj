import { useState } from "react";
import ArchDiagram from "@/components/ArchDiagram";
import TabButton from "@troj/components/buttons/TabButton";

const TABS = [
    { id: "threads", label: "Process & threads" },
    { id: "fsm", label: "I/O & blocking" },
    { id: "lifecycle", label: "Shutdown" },
    { id: "signals", label: "Signals & children" },
    { id: "https", label: "HTTPS (later)" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export default function ArchReference() {
    const [tab, setTab] = useState<TabId>("threads");
    return (
        <div>
            <div className="flex flex-wrap gap-1 border-b border-border mb-3">
                {TABS.map((t) => (
                    <TabButton key={t.id} active={tab === t.id} onClick={() => setTab(t.id)}>
                        {t.label}
                    </TabButton>
                ))}
            </div>
            <div className="rounded-xl border border-border bg-surface-inset p-5 lg:p-6 min-h-[14rem] overflow-x-auto text-sm text-content-secondary leading-relaxed">
                <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] lg:items-start">
                    <ArchDiagram id={tab} />
                    <div className="space-y-2 min-w-0">
                {tab === "threads" && (
                    <>
                        <p className="text-content">
                            I have one <strong className="font-medium text-content">process</strong> (one PID) and two{" "}
                            <strong className="font-medium text-content">threads</strong> in the same address space. The main
                            thread runs my <code className="font-mono text-xs">poll()</code> loop: it owns client file
                            descriptors and drives HTTP. The worker thread does disk jobs only. They share the job rings in{" "}
                            <strong className="font-medium text-content">shared memory</strong>, so I protect those queues with
                            mutexes. Thats classic{" "}
                            <strong className="font-medium text-content">concurrency</strong>: both threads make progress, but
                            only one runs the socket logic at a time on a given FD. Im not doing one thread per client.
                        </p>
                        <p className="text-content-muted text-xs">
                            User mode + POSIX system calls (<code className="font-mono">read</code>/
                            <code className="font-mono">write</code>/<code className="font-mono">openat</code>/
                            <code className="font-mono">poll</code>). Worker never holds live client sockets (lock scoping /
                            critical sections on shared rings only).
                        </p>
                    </>
                )}
                {tab === "fsm" && (
                    <>
                        <p className="text-content">
                            Each TCP connection is a little protocol state machine in my process. When Im waiting on the
                            network or disk, that work is <strong className="font-medium text-content">blocked</strong> on I/O,
                            not burning CPU. Sockets are nonblocking: if <code className="font-mono text-xs">write()</code>{" "}
                            returns <code className="font-mono text-xs">EAGAIN</code>, the connection stays{" "}
                            <strong className="font-medium text-content">blocked</strong> until{" "}
                            <code className="font-mono text-xs">poll()</code> says the FD is writable again. Other clients
                            can still run. Thats how I get concurrency without a thread per connection.
                        </p>
                        <p className="text-content-muted text-xs">
                            My enums: READING_REQ, WAIT_FILE, SENDING_HEADERS, WAIT_PAGE, SENDING_BODY. Page cache uses 4 KB{" "}
                            <strong className="font-medium">pages</strong> / <strong className="font-medium">frames</strong>{" "}
                            (4096 bytes). HEAD skips body stages.
                        </p>
                    </>
                )}
                {tab === "lifecycle" && (
                    <>
                        <p className="text-content">
                            When I type <code className="font-mono text-xs">shutdown</code> or send{" "}
                            <strong className="font-medium text-content">SIGTERM</strong>, I want a{" "}
                            <strong className="font-medium text-content">graceful shutdown</strong>: stop accepting new
                            connections, let active transfers finish up to a deadline, flush the log,{" "}
                            <strong className="font-medium text-content">reap</strong> any{" "}
                            <code className="font-mono text-xs">exec</code> children, join the worker thread, then exit. If
                            something hangs, I can escalate to <strong className="font-medium text-content">forced</strong>{" "}
                            termination (<strong className="font-medium text-content">SIGKILL</strong> style cleanup on
                            children / abort remaining clients). Thats not the happy path, but its the contrast we talked
                            about in class: cooperative cleanup vs forced stop.
                        </p>
                        <p className="text-content-muted text-xs">
                            Phases in the UI: RUNNING, then DRAINING (finishing work), then stopped. Admin{" "}
                            <code className="font-mono text-xs">status</code> shows the counters while this happens.
                        </p>
                    </>
                )}
                {tab === "signals" && (
                    <>
                        <p className="text-content">
                            <strong className="font-medium text-content">SIGINT</strong> /{" "}
                            <strong className="font-medium text-content">SIGTERM</strong> are termination requests I can
                            handle: the handler only pokes a pipe (tiny work), and the main thread does the real shutdown
                            later. I <strong className="font-medium text-content">ignore SIGPIPE</strong> so a broken client
                            doesnt kill my process (same idea as not dying on a bad{" "}
                            <code className="font-mono text-xs">write()</code>). For{" "}
                            <code className="font-mono text-xs">exec</code> helpers,{" "}
                            <strong className="font-medium text-content">SIGCHLD</strong> wakes me to{" "}
                            <strong className="font-medium text-content">reap</strong> with{" "}
                            <code className="font-mono text-xs">waitpid(..., WNOHANG)</code>. If I didnt reap, Id leave{" "}
                            <strong className="font-medium text-content">zombie processes</strong> (child stopped but parent
                            hasnt collected exit status yet).
                        </p>
                        <p className="text-content-muted text-xs">
                            <code className="font-mono text-xs">MSG_NOSIGNAL</code> on sends. Close-on-exec on FDs so exec
                            children dont inherit client sockets.
                        </p>
                    </>
                )}
                {tab === "https" && (
                    <div className="border border-dashed border-status-purple/50 rounded-lg p-4 bg-status-purple/5 space-y-2">
                        <p className="text-content">
                            This binary is plain HTTP in user mode on an unprivileged port, thats what the rubric targets. If
                            I added TLS later, Id terminate in front (reverse proxy) or use a real library on accept. I am
                            not implementing crypto myself.
                        </p>
                        <p className="text-content-muted text-xs">Not in webshell-release for this submission.</p>
                    </div>
                )}
                    </div>
                </div>
            </div>
        </div>
    );
}