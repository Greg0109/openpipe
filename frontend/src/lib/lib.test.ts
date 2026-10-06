import { describe, expect, it } from "vitest";
import type { LogLine } from "../api/types";
import { endStyle, parseAnsi, stripAnsi } from "./ansi";
import { parseDotenv } from "./dotenv";
import {
  firstLine,
  formatDuration,
  liveDuration,
  percent,
  pluralize,
  providerFromUrl,
  relativeTime,
  repoSlugFromUrl,
} from "./format";
import { layoutPipeline } from "./graph";
import {
  buildRows,
  computeWindow,
  filterByJob,
  findMatchRows,
  isNearBottom,
  LogStore,
  linesToText,
  splitMatches,
} from "./logs";
import { isActive, jobProgress, labelOf, toneOf } from "./status";

const line = (seq: number, text: string, job: string | null = "build"): LogLine => ({
  seq,
  ts: "2026-01-01T00:00:00Z",
  job,
  stream: "stdout",
  text,
});

describe("format", () => {
  it("formats durations", () => {
    expect(formatDuration(null)).toBe("-");
    expect(formatDuration(7.4)).toBe("7s");
    expect(formatDuration(75)).toBe("1m 15s");
    expect(formatDuration(3720)).toBe("1h 02m");
  });
  it("derives live durations", () => {
    expect(liveDuration(null, null, null)).toBeNull();
    expect(liveDuration("x", null, 12)).toBe(12);
    const start = "2026-01-01T00:00:00Z";
    expect(liveDuration(start, null, null, Date.parse(start) + 5000)).toBe(5);
  });
  it("formats relative times", () => {
    const now = Date.parse("2026-01-01T12:00:00Z");
    expect(relativeTime(null)).toBe("never");
    expect(relativeTime("2026-01-01T11:59:55Z", now)).toBe("just now");
    expect(relativeTime("2026-01-01T11:55:00Z", now)).toBe("5 minutes ago");
    expect(relativeTime("2025-12-30T12:00:00Z", now)).toBe("2 days ago");
  });
  it("handles text helpers", () => {
    expect(percent(0.874)).toBe("87%");
    expect(firstLine("a\nb")).toBe("a");
    expect(pluralize(1, "job")).toBe("1 job");
    expect(pluralize(2, "job")).toBe("2 jobs");
    expect(providerFromUrl("https://github.com/a/b")).toBe("github");
    expect(providerFromUrl("https://gitlab.example.com/a/b")).toBe("gitlab");
    expect(providerFromUrl("https://example.com/a")).toBeNull();
    expect(repoSlugFromUrl("https://github.com/me/app.git")).toBe("me/app");
    expect(repoSlugFromUrl("git@github.com:me/app.git")).toBe("me/app");
  });
});

describe("status", () => {
  it("maps tones and labels", () => {
    expect(toneOf("error")).toBe("failed");
    expect(toneOf("preparing")).toBe("running");
    expect(toneOf("pending")).toBe("queued");
    expect(labelOf("success")).toBe("Success");
  });
  it("knows active runs and progress", () => {
    expect(isActive("running")).toBe(true);
    expect(isActive("success")).toBe(false);
    expect(jobProgress([])).toBe(0);
    expect(jobProgress([{ status: "success" }, { status: "running" }])).toBe(0.5);
  });
});

describe("ansi", () => {
  it("parses colours and resets", () => {
    const segs = parseAnsi("\x1b[1;31mfail\x1b[0m ok");
    expect(segs).toHaveLength(2);
    expect(segs[0]).toMatchObject({ text: "fail", bold: true, fg: "var(--ansi-1)" });
    expect(segs[1].fg).toBeUndefined();
  });
  it("supports 256 and truecolor", () => {
    expect(parseAnsi("\x1b[38;5;196mx")[0].fg).toBe("rgb(255,0,0)");
    expect(parseAnsi("\x1b[48;2;1;2;3mx")[0].bg).toBe("rgb(1,2,3)");
  });
  it("carries style across lines and strips escapes", () => {
    const carried = endStyle("\x1b[32mgreen");
    expect(parseAnsi("still", carried)[0].fg).toBe("var(--ansi-2)");
    expect(stripAnsi("\x1b[2K\x1b[31mhi\x1b[0m")).toBe("hi");
  });
});

describe("logs", () => {
  it("dedupes and orders", () => {
    const store = new LogStore();
    store.add([line(2, "b"), line(1, "a")]);
    store.add([line(2, "b"), line(3, "c")]);
    expect(store.lines.map((l) => l.seq)).toEqual([1, 2, 3]);
  });
  it("filters by job", () => {
    const lines = [line(1, "a", "x"), line(2, "b", "y")];
    expect(filterByJob(lines, null)).toHaveLength(2);
    expect(filterByJob(lines, "y").map((l) => l.seq)).toEqual([2]);
  });
  it("folds groups", () => {
    const lines = [
      line(1, "##[group]Setup"),
      line(2, "one"),
      line(3, "two"),
      line(4, "##[endgroup]"),
      line(5, "after"),
    ];
    const open = buildRows(lines, new Set());
    expect(open.map((r) => r.kind)).toEqual(["group", "line", "line", "line"]);
    expect(open[0]).toMatchObject({ title: "Setup", count: 2, collapsed: false });
    const closed = buildRows(lines, new Set([1]));
    expect(closed.map((r) => r.line.seq)).toEqual([1, 5]);
    expect(closed[0]).toMatchObject({ collapsed: true });
  });
  it("searches", () => {
    const rows = buildRows(
      [line(1, "Hello"), line(2, "world"), line(3, "\x1b[31mHELLO\x1b[0m")],
      new Set(),
    );
    expect(findMatchRows(rows, "hello")).toEqual([0, 2]);
    expect(findMatchRows(rows, "")).toEqual([]);
    expect(splitMatches("a-b-a", "a")).toEqual([
      { text: "a", match: true },
      { text: "-b-", match: false },
      { text: "a", match: true },
    ]);
    expect(linesToText([line(1, "\x1b[31mx"), line(2, "y")])).toBe("x\ny");
  });
  it("windows and detects the bottom", () => {
    expect(
      computeWindow({
        scrollTop: 0,
        viewportHeight: 100,
        rowHeight: 20,
        rowCount: 1000,
        overscan: 5,
      }),
    ).toEqual({
      start: 0,
      end: 10,
      offsetTop: 0,
      totalHeight: 20000,
    });
    const w = computeWindow({
      scrollTop: 2000,
      viewportHeight: 100,
      rowHeight: 20,
      rowCount: 1000,
      overscan: 5,
    });
    expect(w.start).toBe(95);
    expect(w.offsetTop).toBe(1900);
    expect(isNearBottom(900, 100, 1000)).toBe(true);
    expect(isNearBottom(0, 100, 1000)).toBe(false);
  });
});

describe("graph", () => {
  const jobs = [
    { id: "a", name: "a", stage: "build", needs: [] },
    { id: "b", name: "b", stage: "test", needs: ["a"] },
    { id: "c", name: "c", stage: "test", needs: ["a", "ghost"] },
  ];
  it("lays out gitlab stages as columns", () => {
    const l = layoutPipeline(jobs, { provider: "gitlab", stages: ["build", "test"] });
    expect(l.mode).toBe("stages");
    expect(l.headers.map((h) => h.label)).toEqual(["build", "test"]);
    expect(l.edges.map((e) => e.id)).toEqual(["a->b", "a->c"]);
    expect(l.nodes.find((n) => n.id === "b")?.x).toBeGreaterThan(
      l.nodes.find((n) => n.id === "a")?.x ?? 0,
    );
  });
  it("lays out github jobs by dependency level", () => {
    const l = layoutPipeline(jobs, { provider: "github" });
    expect(l.mode).toBe("lanes");
    expect(l.headers).toHaveLength(2);
  });
  it("survives cycles and empty input", () => {
    const cyc = [
      { id: "x", name: "x", stage: "s", needs: ["y"] },
      { id: "y", name: "y", stage: "s", needs: ["x"] },
    ];
    expect(layoutPipeline(cyc, { provider: "github" }).nodes).toHaveLength(2);
    expect(layoutPipeline([]).width).toBeGreaterThan(0);
  });
});

describe("formatBytes", () => {
  it("scales units", async () => {
    const { formatBytes } = await import("./format");
    expect(formatBytes(null)).toBe("-");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(300 * 1024 ** 2)).toBe("300 MB");
    expect(formatBytes(2.5 * 1024 ** 3)).toBe("2.5 GB");
  });
});

describe("parseDotenv", () => {
  it("handles comments, export, quotes and blank lines", () => {
    const text = "# c\nA=1\nexport B=\"two words\" # tail\nC='x y'\n\nD=val # note\nbad line\n";
    expect(parseDotenv(text)).toEqual({ A: "1", B: "two words", C: "x y", D: "val" });
  });
});
