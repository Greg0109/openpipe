import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { initTheme } from "./lib/theme";
import "./styles/index.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element");

async function boot() {
  // Dev-only demo mode: `VITE_MOCK_API=1 just frontend-dev`. Dead-code eliminated from production builds.
  if (import.meta.env.VITE_MOCK_API === "1") {
    const { installMockApi } = await import("./mock");
    installMockApi();
  }
  initTheme();
  createRoot(root!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void boot();
