import { useCallback, useEffect, useRef, useState } from "react";
import { fetchDocRoot, fetchSnapshot } from "@/api/client";
import { registerLiveRefresh } from "@/api/liveRefresh";
import type { DocRootItem, Snapshot } from "@/types/snapshot";

/** unknown = still polling; live = got JSON snapshot; dead = API unreachable or invalid */
export type ApiLinkState = "unknown" | "live" | "dead";

const empty: Snapshot = {
    phase: "starting",
    pid: null,
    uptime: 0,
    stats: {},
    config: { port: 8088 },
    log: { capacity: 0, pending: 0, written: 0 },
    console: [],
};

const LIVE_POLL_MS = 2500;

function mergeConsole(prev: Snapshot["console"], delta: Snapshot["console"]) {
    if (!delta.length) {
        return prev;
    }
    const seen = new Set(prev.map((l) => l.seq));
    const added = delta.filter((l) => !seen.has(l.seq));
    if (!added.length) {
        return prev;
    }
    return [...prev, ...added].slice(-400);
}

export function useLiveData(livePolling: boolean) {
    const [snap, setSnap] = useState<Snapshot>(empty);
    const [linkState, setLinkState] = useState<ApiLinkState>("unknown");
    const [docRoot, setDocRoot] = useState<DocRootItem[]>([]);
    const consoleAfter = useRef(0);
    const versionSince = useRef(0);
    const pollGen = useRef(0);

    const merge = useCallback((s: Snapshot) => {
        for (const line of s.console) {
            consoleAfter.current = Math.max(consoleAfter.current, line.seq);
        }
        if (typeof s.version === "number") {
            versionSince.current = s.version;
        }
        setSnap((prev) => {
            const console = mergeConsole(prev.console, s.console);
            if (
                prev.phase === s.phase &&
                prev.pid === s.pid &&
                prev.version === s.version &&
                console === prev.console
            ) {
                return prev;
            }
            return { ...s, console };
        });
        setLinkState("live");
    }, []);

    const pull = useCallback(async () => {
        try {
            const result = await fetchSnapshot(consoleAfter.current, versionSince.current);
            if ("unchanged" in result && result.unchanged) {
                versionSince.current = result.version;
                setLinkState("live");
                return;
            }
            merge(result);
        } catch {
            setLinkState("dead");
        }
    }, [merge]);

    useEffect(() => registerLiveRefresh(pull), [pull]);

    useEffect(() => {
        void pull();
    }, [pull]);

    useEffect(() => {
        if (!livePolling) {
            return;
        }

        const generation = ++pollGen.current;
        let cancelled = false;
        let timer = 0;

        const tick = async () => {
            if (cancelled || generation !== pollGen.current || document.hidden) {
                if (!cancelled && generation === pollGen.current) {
                    timer = window.setTimeout(tick, LIVE_POLL_MS);
                }
                return;
            }
            await pull();
            if (!cancelled && generation === pollGen.current) {
                timer = window.setTimeout(tick, LIVE_POLL_MS);
            }
        };

        timer = window.setTimeout(tick, LIVE_POLL_MS);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [livePolling, pull]);

    useEffect(() => {
        if (linkState !== "live") {
            return;
        }
        let cancelled = false;
        void fetchDocRoot()
            .then((items) => {
                if (!cancelled) {
                    setDocRoot(items);
                }
            })
            .catch(() => {
                /* optional */
            });
        return () => {
            cancelled = true;
        };
    }, [linkState]);

    const offline = linkState === "dead";

    return { snap, offline, linkState, docRoot, refresh: pull };
}