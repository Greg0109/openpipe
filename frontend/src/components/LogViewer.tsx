import {
  ArrowDownToLine,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Copy,
  Download,
  Search,
} from "lucide-react";
import { type CSSProperties, memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { LogLine, RunJob } from "../api/types";
import { type AnsiStyle, endStyle, parseAnsi } from "../lib/ansi";
import { formatClock } from "../lib/format";
import {
  buildRows,
  computeWindow,
  filterByJob,
  findMatchRows,
  isNearBottom,
  type LogRow,
  linesToText,
  splitMatches,
} from "../lib/logs";
import { StatusDot } from "./StatusPill";
import { IconButton, Kbd, useToast } from "./ui";

const ROW_HEIGHT = 20;

function styleOf(seg: AnsiStyle): CSSProperties | undefined {
  const style: CSSProperties = {};
  let fg = seg.fg;
  let bg = seg.bg;
  if (seg.inverse) [fg, bg] = [bg ?? "var(--log-bg)", fg ?? "var(--log-fg)"];
  if (fg) style.color = fg;
  if (bg) style.backgroundColor = bg;
  if (seg.bold) style.fontWeight = 650;
  if (seg.dim) style.opacity = 0.65;
  if (seg.italic) style.fontStyle = "italic";
  if (seg.underline || seg.strike)
    style.textDecoration =
      `${seg.underline ? "underline" : ""} ${seg.strike ? "line-through" : ""}`.trim();
  return Object.keys(style).length ? style : undefined;
}

const LineText = memo(function LineText({
  text,
  query,
  initial,
}: {
  text: string;
  query: string;
  initial?: AnsiStyle;
}) {
  const segments = parseAnsi(text, initial);
  return (
    <>
      {segments.map((seg, i) => {
        const style = styleOf(seg);
        const parts = query ? splitMatches(seg.text, query) : null;
        return (
          <span key={i} style={style}>
            {parts
              ? parts.map((p, k) => (p.match ? <mark key={k}>{p.text}</mark> : p.text))
              : seg.text}
          </span>
        );
      })}
    </>
  );
});

export function LogViewer({
  lines,
  version,
  jobs,
  selectedJob,
  onSelectJob,
  loading,
  live,
  runId,
}: {
  lines: LogLine[];
  version: number;
  jobs: RunJob[];
  selectedJob: string | null;
  onSelectJob: (id: string | null) => void;
  loading: boolean;
  live: boolean;
  runId: string;
}) {
  const toast = useToast();
  const scroller = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState(400);
  const [follow, setFollow] = useState(true);
  const [query, setQuery] = useState("");
  const [matchIndex, setMatchIndex] = useState(0);
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const searchRef = useRef<HTMLInputElement>(null);

  const jobLines = useMemo(() => filterByJob(lines, selectedJob), [lines, selectedJob, version]);
  const rows = useMemo(() => buildRows(jobLines, collapsed), [jobLines, collapsed]);
  const matches = useMemo(() => findMatchRows(rows, query), [rows, query]);
  const win = computeWindow({
    scrollTop,
    viewportHeight: viewport,
    rowHeight: ROW_HEIGHT,
    rowCount: rows.length,
  });

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    setViewport(el.clientHeight);
    const ro = new ResizeObserver(() => setViewport(el.clientHeight));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Auto-follow: stick to the bottom as lines arrive.
  useEffect(() => {
    const el = scroller.current;
    if (follow && el) el.scrollTop = el.scrollHeight;
  }, [rows.length, follow]);

  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    setScrollTop(el.scrollTop);
    const near = isNearBottom(el.scrollTop, el.clientHeight, el.scrollHeight);
    setFollow((f) => (f === near ? f : near));
  }, []);

  const jumpTo = useCallback((rowIndex: number) => {
    const el = scroller.current;
    if (!el) return;
    setFollow(false);
    el.scrollTop = Math.max(0, rowIndex * ROW_HEIGHT - el.clientHeight / 2);
  }, []);

  useEffect(() => {
    if (matches.length) jumpTo(matches[Math.min(matchIndex, matches.length - 1)]);
  }, [matchIndex, matches.length === 0 ? 0 : matches[0], jumpTo]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing =
        !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
      const slash = e.key === "/" && !typing && !e.metaKey && !e.ctrlKey;
      if (
        slash ||
        ((e.metaKey || e.ctrlKey) &&
          e.key.toLowerCase() === "f" &&
          scroller.current?.closest(".logs")?.matches(":hover, :focus-within"))
      ) {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const toggleGroup = (seq: number) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(seq)) next.delete(seq);
      else next.add(seq);
      return next;
    });

  const step = (dir: 1 | -1) => {
    if (!matches.length) return;
    setMatchIndex((i) => (i + dir + matches.length) % matches.length);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(linesToText(jobLines));
      toast(`Copied ${jobLines.length.toLocaleString()} lines`, "success");
    } catch {
      toast("Clipboard not available", "error");
    }
  };

  const download = () => {
    const blob = new Blob([linesToText(jobLines)], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `run-${runId.slice(0, 8)}${selectedJob ? `-${selectedJob.replace(/[^\w.-]+/g, "_")}` : ""}.log`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  // Style carry-over across the first visible line is approximated by scanning up to 30 prior lines.
  const visible = rows.slice(win.start, win.end);
  const activeRow = matches.length ? matches[Math.min(matchIndex, matches.length - 1)] : -1;
  const initialStyle = useMemo<AnsiStyle>(() => {
    let style: AnsiStyle = {};
    for (let i = Math.max(0, win.start - 30); i < win.start; i++) {
      const r = rows[i];
      if (r?.kind === "line") style = endStyle(r.line.text, style);
    }
    return style;
  }, [rows, win.start]);

  const gutter = Math.max(3, String(rows[rows.length - 1]?.number ?? 0).length);

  return (
    <section className="logs card" aria-label="Logs">
      <div className="logs-tabs" role="tablist" aria-label="Job logs">
        <button
          type="button"
          role="tab"
          aria-selected={selectedJob === null}
          className={`ltab${selectedJob === null ? " active" : ""}`}
          onClick={() => onSelectJob(null)}
        >
          All jobs
        </button>
        {jobs.map((job) => (
          <button
            type="button"
            role="tab"
            key={job.id}
            aria-selected={selectedJob === job.id}
            className={`ltab${selectedJob === job.id ? " active" : ""}`}
            onClick={() => onSelectJob(job.id)}
          >
            <StatusDot status={job.status} />
            {job.name}
          </button>
        ))}
      </div>
      <div className="logs-toolbar">
        <label className="log-search">
          <Search size={14} aria-hidden />
          <input
            ref={searchRef}
            type="search"
            placeholder="Search logs"
            value={query}
            aria-label="Search logs"
            onChange={(e) => {
              setQuery(e.target.value);
              setMatchIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") step(e.shiftKey ? -1 : 1);
            }}
          />
          {query ? (
            <span className="log-count">
              {matches.length
                ? `${Math.min(matchIndex, matches.length - 1) + 1}/${matches.length}`
                : "0"}
            </span>
          ) : (
            <Kbd>/</Kbd>
          )}
        </label>
        <IconButton label="Previous match" onClick={() => step(-1)} disabled={!matches.length}>
          <ChevronUp size={15} />
        </IconButton>
        <IconButton label="Next match" onClick={() => step(1)} disabled={!matches.length}>
          <ChevronDown size={15} />
        </IconButton>
        <span className="toolbar-spacer" />
        <span className="log-meta">{rows.length.toLocaleString()} lines</span>
        <IconButton label="Copy log" onClick={copy}>
          <Copy size={15} />
        </IconButton>
        <IconButton label="Download log" onClick={download}>
          <Download size={15} />
        </IconButton>
        <button
          type="button"
          className={`follow${follow ? " on" : ""}`}
          aria-pressed={follow}
          onClick={() => {
            setFollow(true);
            const el = scroller.current;
            if (el) el.scrollTop = el.scrollHeight;
          }}
        >
          <ArrowDownToLine size={14} aria-hidden />
          Follow
          {live && <span className="live-dot" aria-hidden />}
        </button>
      </div>
      <div className="logs-body" ref={scroller} onScroll={onScroll} role="log" aria-live="off">
        {loading && rows.length === 0 ? (
          <div className="logs-placeholder">Loading logs...</div>
        ) : rows.length === 0 ? (
          <div className="logs-placeholder">
            {live ? "Waiting for output..." : "No log output for this selection."}
          </div>
        ) : (
          <div style={{ height: win.totalHeight, position: "relative" }}>
            <div style={{ transform: `translateY(${win.offsetTop}px)` }}>
              {visible.map((row, i) => (
                <Row
                  key={row.line.seq}
                  row={row}
                  gutter={gutter}
                  query={query}
                  active={win.start + i === activeRow}
                  initial={i === 0 ? initialStyle : undefined}
                  onToggle={toggleGroup}
                  showJob={selectedJob === null && !!row.line.job}
                />
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

const Row = memo(function Row({
  row,
  gutter,
  query,
  active,
  initial,
  onToggle,
  showJob,
}: {
  row: LogRow;
  gutter: number;
  query: string;
  active: boolean;
  initial?: AnsiStyle;
  onToggle: (seq: number) => void;
  showJob: boolean;
}) {
  const cls = `lrow${row.line.stream === "stderr" ? " err" : ""}${row.line.stream === "system" ? " sys" : ""}${active ? " hit" : ""}`;
  if (row.kind === "group") {
    return (
      <div className={`${cls} group`} style={{ height: ROW_HEIGHT }}>
        <span className="lnum" style={{ width: `${gutter + 1}ch` }}>
          {row.number}
        </span>
        <button
          type="button"
          className="lgroup"
          onClick={() => onToggle(row.line.seq)}
          aria-expanded={!row.collapsed}
        >
          {row.collapsed ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
          <span className="lgroup-title">
            <LineText text={row.title} query={query} />
          </span>
          {row.collapsed && <span className="lgroup-count">{row.count} lines</span>}
        </button>
      </div>
    );
  }
  return (
    <div className={cls} style={{ height: ROW_HEIGHT }}>
      <span className="lnum" style={{ width: `${gutter + 1}ch` }}>
        {row.number}
      </span>
      <span className="lts">{formatClock(row.line.ts)}</span>
      {showJob && <span className="ljob">{row.line.job}</span>}
      <span className={`ltext${row.depth ? " indent" : ""}`}>
        <LineText text={row.line.text} query={query} initial={initial} />
      </span>
    </div>
  );
});
