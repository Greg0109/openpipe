import { useCallback, useSyncExternalStore } from "react";

export type Theme = "dark" | "light";

const KEY = "openpipe.theme";
const listeners = new Set<() => void>();

function stored(): Theme | null {
  try {
    const t = localStorage.getItem(KEY);
    return t === "light" || t === "dark" ? t : null;
  } catch {
    return null;
  }
}

function current(): Theme {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

function apply(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // storage unavailable: the theme just won't persist
  }
  for (const l of listeners) l();
}

/** Apply the saved theme, falling back to the OS preference. Call once at startup. */
export function initTheme(): void {
  const saved = stored();
  const preferred =
    typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: light)").matches
      ? "light"
      : "dark";
  document.documentElement.dataset.theme = saved ?? preferred;
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useTheme(): [Theme, () => void] {
  const theme = useSyncExternalStore(subscribe, current, () => "dark" as Theme);
  const toggle = useCallback(() => apply(current() === "dark" ? "light" : "dark"), []);
  return [theme, toggle];
}
