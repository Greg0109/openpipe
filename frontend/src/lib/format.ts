import type { Provider } from "../api/types";

/** `75` -> `1m 15s`. Null/undefined -> `-`. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || Number.isNaN(seconds)) return "-";
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total}s`;
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

/** Duration of a run/job: the stored value when finished, else time since `startedAt`. */
export function liveDuration(
  startedAt: string | null,
  finishedAt: string | null,
  stored: number | null,
  now: number = Date.now(),
): number | null {
  if (stored != null) return stored;
  if (!startedAt) return null;
  const start = Date.parse(startedAt);
  const end = finishedAt ? Date.parse(finishedAt) : now;
  return Math.max(0, (end - start) / 1000);
}

/** `0.874` -> `87%`. */
export function percent(ratio: number): string {
  return `${Math.round(ratio * 100)}%`;
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** `3 minutes ago`, `just now`, or `never` for null. */
export function relativeTime(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "never";
  const diff = (Date.parse(iso) - now) / 1000;
  if (Number.isNaN(diff)) return "never";
  if (Math.abs(diff) < 10) return "just now";
  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  for (const [unit, size] of UNITS) {
    if (Math.abs(diff) >= size) return rtf.format(Math.round(diff / size), unit);
  }
  return rtf.format(Math.round(diff), "second");
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" });
}

/** `14:03:07` for log timestamps. */
export function formatClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("en-GB", { hour12: false });
}

export function firstLine(text: string): string {
  return text.split("\n", 1)[0].trim();
}

export function pluralize(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

export function providerFromUrl(url: string | null | undefined): Provider | null {
  if (!url) return null;
  if (/github\./i.test(url)) return "github";
  if (/gitlab/i.test(url)) return "gitlab";
  return null;
}

/** `https://github.com/me/app.git` or `git@github.com:me/app.git` -> `me/app`. */
export function repoSlugFromUrl(url: string): string {
  const clean = url
    .trim()
    .replace(/\.git$/, "")
    .replace(/\/+$/, "");
  const path = clean.includes("://") ? clean.split("/").slice(3).join("/") : clean.split(":").pop();
  return path || clean;
}

/** `1536` -> `1.5 KB`. Null/undefined -> `-`. */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || Number.isNaN(bytes)) return "-";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = Math.max(0, bytes);
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value >= 10 || i === 0 ? Math.round(value) : value.toFixed(1)} ${units[i]}`;
}
