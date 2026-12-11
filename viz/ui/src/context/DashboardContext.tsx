import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { useLiveData, type ApiLinkState } from "@/hooks/useLiveData";
import type { DocRootItem, Snapshot } from "@/types/snapshot";

type Ctx = {
    paused: boolean;
    setPaused: (v: boolean | ((p: boolean) => boolean)) => void;
    snap: Snapshot;
    offline: boolean;
    linkState: ApiLinkState;
    docRoot: DocRootItem[];
    manualChecks: Set<string>;
    toggleFeature: (id: string) => void;
};

const DashboardContext = createContext<Ctx | null>(null);

export function DashboardProvider({ children }: { children: ReactNode }) {
    /** When true, background /api/snapshot polling is off (default — avoids noisy devtools traffic). */
    const [paused, setPaused] = useState(true);
    const [manualChecks, setManualChecks] = useState<Set<string>>(() => new Set());
    const { snap, offline, linkState, docRoot } = useLiveData(!paused);

    const toggleFeature = (id: string) => {
        setManualChecks((prev) => {
            const next = new Set(prev);
            if (next.has(id)) {
                next.delete(id);
            } else {
                next.add(id);
            }
            return next;
        });
    };

    const value = useMemo(
        () => ({ paused, setPaused, snap, offline, linkState, docRoot, manualChecks, toggleFeature }),
        [paused, snap, offline, linkState, docRoot, manualChecks],
    );

    return <DashboardContext.Provider value={value}>{children}</DashboardContext.Provider>;
}

export function useDashboard() {
    const ctx = useContext(DashboardContext);
    if (!ctx) {
        throw new Error("useDashboard outside provider");
    }
    return ctx;
}