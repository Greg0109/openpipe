import type { LogLine } from "../api/types";
import { stripAnsi } from "./ansi";

/** Append-only, seq-ordered line buffer. Duplicates (initial fetch racing SSE) are dropped. */
export class LogStore {
  lines: LogLine[] = [];
  private seen = new Set<number>();

  add(incoming: LogLine[]): void {
    let sorted = true;
    for (const line of incoming) {
      if (this.seen.has(line.seq)) continue;
      this.seen.add(line.seq);
      const last = this.lines[this.lines.length - 1];
      if (last && line.seq < last.seq) sorted = false;
      this.lines.push(line);
    }
    if (!sorted) this.lines.sort((a, b) => a.seq - b.seq);
  }
}

export function filterByJob(lines: LogLine[], job: string | null): LogLine[] {
  return job === null ? lines : lines.filter((l) => l.job === job);
}

export type LogRow =
  | { kind: "line"; line: LogLine; number: number; depth: number }
  | {
      kind: "group";
      line: LogLine;
      number: number;
      title: string;
      count: number;
      collapsed: boolean;
    };

// GitHub Actions / act: `##[group]Title` ... `##[endgroup]`, also `::group::Title` ... `::endgroup::`.
const GROUP_START = /^(?:##\[group\]|::group::)(.*)$/;
const GROUP_END = /^(?:##\[endgroup\]|::endgroup::)\s*$/;

/**
 * Turn lines into display rows. Group markers become foldable header rows; the lines inside a collapsed
 * group (and the end marker) are omitted. `collapsed` holds the `seq` of each collapsed group header.
 */
export function buildRows(lines: LogLine[], collapsed: Set<number>): LogRow[] {
  const rows: LogRow[] = [];
  let open: { index: number; seq: number; count: number } | null = null;
  lines.forEach((line, i) => {
    const text = stripAnsi(line.text);
    const start = GROUP_START.exec(text);
    if (start) {
      const isCollapsed = collapsed.has(line.seq);
      rows.push({
        kind: "group",
        line,
        number: i + 1,
        title: start[1].trim() || "group",
        count: 0,
        collapsed: isCollapsed,
      });
      open = { index: rows.length - 1, seq: line.seq, count: 0 };
      return;
    }
    if (GROUP_END.test(text)) {
      open = null;
      return;
    }
    if (open) {
      open.count++;
      const header = rows[open.index];
      if (header.kind === "group") header.count = open.count;
      if (collapsed.has(open.seq)) return;
    }
    rows.push({ kind: "line", line, number: i + 1, depth: open ? 1 : 0 });
  });
  return rows;
}

export function rowText(row: LogRow): string {
  return stripAnsi(row.kind === "group" ? row.title : row.line.text);
}

/** Indices of the rows that contain `query` (case-insensitive). */
export function findMatchRows(rows: LogRow[], query: string): number[] {
  if (!query) return [];
  const q = query.toLowerCase();
  const hits: number[] = [];
  rows.forEach((row, i) => {
    if (rowText(row).toLowerCase().includes(q)) hits.push(i);
  });
  return hits;
}

/** Split `text` into alternating plain / matching parts. */
export function splitMatches(text: string, query: string): { text: string; match: boolean }[] {
  if (!query) return [{ text, match: false }];
  const parts: { text: string; match: boolean }[] = [];
  const lower = text.toLowerCase();
  const q = query.toLowerCase();
  let pos = 0;
  for (let at = lower.indexOf(q, pos); at !== -1; at = lower.indexOf(q, pos)) {
    if (at > pos) parts.push({ text: text.slice(pos, at), match: false });
    parts.push({ text: text.slice(at, at + q.length), match: true });
    pos = at + q.length;
  }
  if (pos < text.length || parts.length === 0) parts.push({ text: text.slice(pos), match: false });
  return parts;
}

export function linesToText(lines: LogLine[]): string {
  return lines.map((l) => stripAnsi(l.text)).join("\n");
}

export function isNearBottom(
  scrollTop: number,
  clientHeight: number,
  scrollHeight: number,
  threshold = 48,
): boolean {
  return scrollHeight - (scrollTop + clientHeight) <= threshold;
}

export interface Window {
  start: number;
  end: number;
  offsetTop: number;
  totalHeight: number;
}

/** Visible slice of a fixed-row-height list, with a few rows of overscan. */
export function computeWindow({
  scrollTop,
  viewportHeight,
  rowHeight,
  rowCount,
  overscan = 20,
}: {
  scrollTop: number;
  viewportHeight: number;
  rowHeight: number;
  rowCount: number;
  overscan?: number;
}): Window {
  const first = Math.floor(scrollTop / rowHeight);
  const visible = Math.ceil(viewportHeight / rowHeight);
  const start = Math.max(0, Math.min(rowCount, first - overscan));
  const end = Math.min(rowCount, first + visible + overscan);
  return { start, end, offsetTop: start * rowHeight, totalHeight: rowCount * rowHeight };
}
