import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

const here = path.dirname(fileURLToPath(import.meta.url));
const trojVendored = path.resolve(here, "src/troj");
const trojExternal = process.env.TROJ_DASHBOARD_FRONTEND
    ? path.resolve(process.env.TROJ_DASHBOARD_FRONTEND, "src")
    : null;

export default defineConfig({
    plugins: [react(), tailwindcss()],
    resolve: {
        alias: {
            "@": path.resolve(here, "src"),
            // Vendored UI primitives in-tree for submission; optional external monorepo for local dev.
            "@troj": trojExternal ?? trojVendored,
        },
    },
    build: {
        outDir: path.resolve(here, "../static/build"),
        emptyOutDir: true,
    },
    server: {
        port: 5173,
        proxy: apiProxy(),
    },
    preview: {
        port: 8090,
        proxy: apiProxy(),
    },
});

function apiProxy() {
    const target = process.env.LIVE_VIEW_API ?? "http://127.0.0.1:8090";
    return {
        "/api": { target, changeOrigin: true },
    } as const;
}