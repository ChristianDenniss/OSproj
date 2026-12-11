export function bytes(n: number | undefined | null): string {
    if (n === undefined || n === null) {
        return "?";
    }
    if (n < 1024) {
        return `${n} B`;
    }
    if (n < 1024 * 1024) {
        return `${(n / 1024).toFixed(1)} KB`;
    }
    return `${(n / 1024 / 1024).toFixed(2)} MB`;
}

export function clock(ts: number): string {
    const d = new Date(ts * 1000);
    return `${d.toTimeString().slice(0, 8)}.${String(d.getMilliseconds()).padStart(3, "0")}`;
}

export function hue(text: string): number {
    let h = 0;
    for (const ch of text) {
        h = (h * 31 + ch.charCodeAt(0)) % 360;
    }
    return h;
}