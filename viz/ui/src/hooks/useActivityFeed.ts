import { useCallback, useEffect, useRef, useState } from "react";
import { fetchActivity } from "@/api/client";
import type { ActivityLine } from "@/types/snapshot";

const POLL_MS = 1000;

function mergeLines(prev: ActivityLine[], delta: ActivityLine[]) {
    if (!delta.length) {
        return prev;
    }
    const seen = new Set(prev.map((l) => l.seq));
    const added = delta.filter((l) => !seen.has(l.seq));
    if (!added.length) {
        return prev;
    }
    return [...prev, ...added].slice(-600);
}

/** Lightweight poll only while this hook is mounted (Activity page). */
export function useActivityFeed() {
    const [lines, setLines] = useState<ActivityLine[]>([]);
    const [live, setLive] = useState(true);
    const after = useRef(0);

    const pull = useCallback(async () => {
        try {
            const data = await fetchActivity(after.current);
            if (data.lines.length) {
                for (const line of data.lines) {
                    after.current = Math.max(after.current, line.seq);
                }
                setLines((prev) => mergeLines(prev, data.lines));
            } else if (data.last_seq > after.current) {
                after.current = data.last_seq;
            }
            setLive(true);
        } catch {
            setLive(false);
        }
    }, []);

    useEffect(() => {
        void pull();
        const id = window.setInterval(() => {
            if (!document.hidden) {
                void pull();
            }
        }, POLL_MS);
        return () => clearInterval(id);
    }, [pull]);

    return { lines, live, refresh: pull };
}