/** One-off snapshot pull after admin/traffic actions (no background polling). */
type RefreshFn = () => void | Promise<void>;

let refresh: RefreshFn | null = null;

export function registerLiveRefresh(fn: RefreshFn) {
    refresh = fn;
    return () => {
        if (refresh === fn) {
            refresh = null;
        }
    };
}

export function requestLiveRefresh() {
    void refresh?.();
}