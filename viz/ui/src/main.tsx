import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "@/App";
import "@troj/styles/globals.css";

const app = <App />;
createRoot(document.getElementById("root")!).render(
    import.meta.env.DEV ? <StrictMode>{app}</StrictMode> : app,
);