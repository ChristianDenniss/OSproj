export type TrafficManual = {
    curl: string;
    postman: {
        method: string;
        url: string;
        headers: { key: string; value: string }[];
        note?: string;
    };
    note?: string;
};

function host(port: number) {
    return `127.0.0.1:${port}`;
}

function simple(method: string, port: number, path: string, extraHeaders: string[] = []): TrafficManual {
    const url = `http://${host(port)}${path}`;
    const hdrLines = ["Host: 127.0.0.1", "Connection: close", ...extraHeaders];
    const curlHdrs = hdrLines.map((h) => `-H '${h.replace(/'/g, "'\\''")}'`).join(" ");
    const curl =
        method === "GET"
            ? `curl -i ${curlHdrs} '${url}'`
            : `curl -i -X ${method} ${curlHdrs} '${url}'`;
    const postmanHeaders = hdrLines.map((line) => {
        const i = line.indexOf(":");
        return { key: line.slice(0, i).trim(), value: line.slice(i + 1).trim() };
    });
    return {
        curl,
        postman: { method, url, headers: postmanHeaders },
    };
}

/** curl / Postman equivalents for dashboard demo traffic (port = webshell HTTP, not :8090). */
export function trafficManual(kind: string, port: number): TrafficManual {
    const h = host(port);

    switch (kind) {
        case "keepalive":
            return {
                curl: `# One connection, three GETs (curl reuses HTTP/1.1 to the same host)
curl -i --http1.1 -H 'Connection: keep-alive' 'http://${h}/index.html' \\
  --next -i --http1.1 -H 'Connection: keep-alive' 'http://${h}/style.css' \\
  --next -i --http1.1 -H 'Connection: keep-alive' 'http://${h}/app.js'`,
                postman: {
                    method: "GET",
                    url: `http://${h}/index.html`,
                    headers: [{ key: "Connection", value: "keep-alive" }],
                    note: "Send GET /index.html, /style.css, /app.js on the same HTTP/1.1 connection (disable “close connection” between requests).",
                },
            };
        case "pipeline":
            return {
                curl: `# Two requests in one TCP write (netcat)
{ printf 'GET /data.json HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\nConnection: keep-alive\\r\\n\\r\\n'; \\
  printf 'HEAD /logo.png HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\nConnection: close\\r\\n\\r\\n'; } | nc 127.0.0.1 ${port}`,
                postman: {
                    method: "GET",
                    url: `http://${h}/data.json`,
                    headers: [{ key: "Connection", value: "keep-alive" }],
                    note: "Postman does not pipeline easily. Use the nc one-liner, or send HEAD /logo.png immediately after GET /data.json on a raw socket tool.",
                },
                note: "Pipelining needs one send with two requests; curl sends one at a time unless you use nc.",
            };
        case "burst":
            return {
                curl: `for i in $(seq 20); do
  curl -s -o /dev/null -w "%{http_code} " 'http://${h}/logo.png' &
done
wait
echo`,
                postman: {
                    method: "GET",
                    url: `http://${h}/logo.png`,
                    headers: [{ key: "Connection", value: "close" }],
                    note: "Run the same request 20 times in parallel (Postman Runner collection with 20 iterations, or duplicate tabs).",
                },
            };
        case "slow":
            return {
                curl: `# Slow consumer so send() hits EAGAIN (needs pv)
curl -N 'http://${h}/big.bin' | pv -L 32K > /dev/null`,
                postman: {
                    method: "GET",
                    url: `http://${h}/big.bin`,
                    headers: [{ key: "Connection", value: "close" }],
                    note: "GET /big.bin (~8 MiB). A slow download client stresses non-blocking sends; the UI opens a socket with a tiny recv buffer.",
                },
                note: "Closest curl version uses pv to read slowly; the dashboard button uses a raw socket like the server test harness.",
            };
        case "idle":
            return {
                curl: `# Open TCP, send no HTTP bytes; server times out ~30s
nc 127.0.0.1 ${port}`,
                postman: {
                    method: "GET",
                    url: `http://${h}/`,
                    headers: [],
                    note: "Postman always sends a request. For idle timeout, use nc: connect and send nothing for 30 seconds.",
                },
                note: "Idle = connected socket with zero bytes sent.",
            };
        default:
            if (kind.includes(" ")) {
                const [method, path] = kind.split(" ", 2);
                return simple(method, port, path);
            }
            return simple("GET", port, kind);
    }
}