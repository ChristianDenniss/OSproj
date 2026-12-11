import { requestLiveRefresh } from "@/api/liveRefresh";
import type {
    ActivityPayload,
    DocRootItem,
    InspectPayload,
    Snapshot,
    SnapshotUnchanged,
} from "@/types/snapshot";

export type SnapshotPoll = Snapshot | SnapshotUnchanged;

export class ApiError extends Error {
    constructor(message: string) {
        super(message);
        this.name = "ApiError";
    }
}

function assertSnapshot(data: unknown): Snapshot {
    if (
        typeof data !== "object" ||
        data === null ||
        typeof (data as Snapshot).phase !== "string" ||
        typeof (data as Snapshot).config !== "object"
    ) {
        throw new ApiError("API returned HTML or junk. Open the URL from make live, not static files only.");
    }
    return data as Snapshot;
}

async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
    let res: Response;
    try {
        res = await fetch(input, init);
    } catch {
        throw new ApiError("Cannot reach the live-view API. Run make live and open that URL (not static files alone).");
    }
    if (!res.ok) {
        throw new ApiError(`API error ${res.status}`);
    }
    const ctype = res.headers.get("content-type") ?? "";
    if (!ctype.includes("application/json")) {
        throw new ApiError("Expected JSON from /api. Is python3 viz/run.py serving this port?");
    }
    return res;
}

export async function fetchSnapshot(
    consoleAfter: number,
    since = 0,
    signal?: AbortSignal,
): Promise<SnapshotPoll> {
    const q = new URLSearchParams({ console: String(consoleAfter) });
    if (since > 0) {
        q.set("since", String(since));
    }
    let res: Response;
    try {
        res = await fetch(`/api/snapshot?${q}`, { signal });
    } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
            throw err;
        }
        throw new ApiError("Cannot reach the live-view API. Run make live and open that URL (not static files alone).");
    }
    if (!res.ok) {
        throw new ApiError(`API error ${res.status}`);
    }
    const ctype = res.headers.get("content-type") ?? "";
    if (!ctype.includes("application/json")) {
        throw new ApiError("Expected JSON from /api. Is python3 viz/run.py serving this port?");
    }
    const data: unknown = await res.json();
    if (typeof data === "object" && data !== null && (data as SnapshotUnchanged).unchanged === true) {
        return data as SnapshotUnchanged;
    }
    return assertSnapshot(data);
}

export async function fetchActivity(after: number): Promise<ActivityPayload> {
    const res = await apiFetch(`/api/activity?after=${after}`);
    const data: unknown = await res.json();
    if (typeof data !== "object" || data === null || !Array.isArray((data as ActivityPayload).lines)) {
        throw new ApiError("Invalid /api/activity response");
    }
    return data as ActivityPayload;
}

export async function fetchInspect(type: string, key: string): Promise<InspectPayload> {
    const q = new URLSearchParams({ type, key });
    const res = await apiFetch(`/api/inspect?${q}`);
    return res.json() as Promise<InspectPayload>;
}

export async function fetchDocRoot(): Promise<DocRootItem[]> {
    const res = await apiFetch("/api/docroot");
    const data = await res.json();
    if (!Array.isArray(data)) {
        throw new ApiError("Invalid /api/docroot response");
    }
    return data as DocRootItem[];
}

export async function postCommand(text: string): Promise<boolean> {
    try {
        await apiFetch("/api/command", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text }),
        });
        requestLiveRefresh();
        window.setTimeout(() => requestLiveRefresh(), 500);
        return true;
    } catch {
        return false;
    }
}

export async function postRequest(kind: string): Promise<boolean> {
    try {
        await apiFetch("/api/request", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ kind }),
        });
        requestLiveRefresh();
        window.setTimeout(() => requestLiveRefresh(), 500);
        return true;
    } catch {
        return false;
    }
}