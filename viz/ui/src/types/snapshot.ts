/** Tiny poll response when stats/console delta are unchanged (fewer full JSON payloads). */
export type SnapshotUnchanged = { unchanged: true; version: number };

export interface Snapshot {
    version?: number;
    phase: string;
    pid: number | null;
    uptime: number;
    stats: Record<string, number | string | undefined>;
    config: { port: number; ui_port?: number; demo_root?: boolean; root_abs?: string };
    log: { capacity: number; pending: number; written: number };
    console: { seq: number; text: string; source?: string }[];
}

export interface DocRootItem {
    path: string;
    mode: string;
    owner: string;
    status: number;
    why: string;
}

export type ActivityKind = "admin" | "server" | "http" | "access" | "system";

export interface ActivityLine {
    seq: number;
    ts: number;
    kind: ActivityKind;
    text: string;
    detail?: string | null;
}

export interface ActivityPayload {
    lines: ActivityLine[];
    last_seq: number;
}

export interface InspectPayload {
    title: string;
    sections: { title: string; text?: string; rows?: [string, string, string?][] }[];
}