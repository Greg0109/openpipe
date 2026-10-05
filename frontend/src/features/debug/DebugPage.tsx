import { Boxes, Cpu, Layers, MemoryStick, Server } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import type { DebugInfo } from "../../api/types";
import { type Bar, BarChart, LineChart } from "../../components/Charts";
import { Kpi } from "../../components/Kpi";
import { PageHeader } from "../../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../../components/ui";
import { useDebug, useRepositories, useSettings } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { formatBytes, formatDuration, percent } from "../../lib/format";
import { toneOf } from "../../lib/status";
import { runSourceName } from "../runs/RunsTable";

const HISTORY = 60;

interface Point {
  t: number;
  cpu: number;
  mem: number;
}

/** Rolling client-side history of the engine-wide container usage (one point per refresh). */
function useHistory(data: DebugInfo | undefined, updatedAt: number): Point[] {
  const [points, setPoints] = useState<Point[]>([]);
  const start = useRef(Date.now());
  useEffect(() => {
    if (!data) return;
    const cpu = data.containers.reduce((a, c) => a + c.cpu_percent, 0);
    const mem = data.containers.reduce((a, c) => a + c.memory_bytes, 0);
    const t = (Date.now() - start.current) / 1000;
    setPoints((prev) => [...prev, { t, cpu, mem }].slice(-HISTORY));
  }, [updatedAt]);
  return points;
}

function Meter({ value }: { value: number }) {
  return (
    <span className="meter" aria-hidden>
      <i style={{ width: `${Math.min(100, Math.max(0, value))}%` }} />
    </span>
  );
}

export function DebugPage() {
  useDocumentTitle("Debug");
  const debug = useDebug();
  const repos = useRepositories();
  const settings = useSettings();
  const data = debug.data;
  const history = useHistory(data, debug.dataUpdatedAt);

  const finished = useMemo(
    () => (data?.runs ?? []).filter((r) => r.duration_seconds != null).reverse(),
    [data?.runs],
  );
  const durationBars: Bar[] = finished.map((r) => ({
    id: r.id,
    label: `#${r.number}`,
    value: r.duration_seconds ?? 0,
    tone: toneOf(r.status),
    title: `#${r.number} ${runSourceName(r, repos.data)}: ${formatDuration(r.duration_seconds)} (${r.status})`,
  }));
  const memoryBars: Bar[] = finished
    .filter((r) => r.resources)
    .map((r) => ({
      id: r.id,
      label: `#${r.number}`,
      value: r.resources?.peak_memory_bytes ?? 0,
      tone: toneOf(r.status),
      title: `#${r.number} ${runSourceName(r, repos.data)}: peak ${formatBytes(r.resources?.peak_memory_bytes)}`,
    }));

  if (debug.isError)
    return (
      <>
        <PageHeader title="Debug" />
        <ErrorState error={debug.error} onRetry={() => debug.refetch()} />
      </>
    );

  const concurrency = Number(
    settings.data?.fields.find((f) => f.key === "runner.max_concurrent_runs")?.value ?? 1,
  );
  const baseline = data?.host.cgroup_memory_bytes ?? data?.host.process_rss_bytes ?? null;
  const peak = data?.totals.max_peak_memory_bytes ?? null;
  const suggested = peak != null && baseline != null ? baseline + peak * concurrency : null;
  const engine = data?.engine;

  return (
    <>
      <PageHeader
        title="Debug"
        subtitle="Docker engine, live container usage and how long and how heavy each run was. Refreshes every 5 seconds."
      />
      <div className="kpis">
        {data ? (
          <>
            <Kpi
              icon={<Server size={18} />}
              label="Docker engine"
              value={engine?.available ? `v${engine.version}` : "offline"}
              sub={
                engine?.available
                  ? `${engine.os ?? ""} · ${engine.storage_driver ?? ""}`
                  : (engine?.error ?? "")
              }
              tone={engine?.available ? "success" : undefined}
            />
            <Kpi
              icon={<Boxes size={18} />}
              label="Containers"
              value={`${engine?.containers_running ?? 0} / ${engine?.containers ?? 0}`}
              sub={`running / total · ${engine?.images ?? 0} images`}
            />
            <Kpi
              icon={<Cpu size={18} />}
              label="Engine CPUs"
              value={engine?.cpus || data.host.cpu_count}
              sub={`load ${data.host.load_avg.join(" · ") || "n/a"}`}
            />
            <Kpi
              icon={<MemoryStick size={18} />}
              label="OpenPipe memory"
              value={formatBytes(baseline)}
              sub={
                data.host.cgroup_memory_limit_bytes
                  ? `limit ${formatBytes(data.host.cgroup_memory_limit_bytes)}`
                  : `peak ${formatBytes(data.host.process_peak_rss_bytes)}`
              }
            />
            <Kpi
              icon={<Layers size={18} />}
              label="Heaviest run"
              value={formatBytes(peak)}
              sub={
                data.totals.max_peak_cpu_percent != null
                  ? `${Math.round(data.totals.max_peak_cpu_percent)}% CPU peak`
                  : "no measured runs yet"
              }
            />
          </>
        ) : (
          ["a", "b", "c", "d", "e"].map((k) => <Skeleton key={k} height={84} />)
        )}
      </div>

      <section className="card">
        <header className="card-head">
          <h2>Live containers</h2>
          <span className="muted">
            {data?.containers.length ?? 0} running · last {history.length} refreshes below
          </span>
        </header>
        {data && data.containers.length === 0 ? (
          <EmptyState icon={<Boxes size={20} />} title="No containers running">
            Containers appear here while a pipeline executes.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Container</th>
                  <th>Image</th>
                  <th className="num">CPU</th>
                  <th>Memory</th>
                  <th>Run</th>
                </tr>
              </thead>
              <tbody>
                {data?.containers.map((c) => (
                  <tr key={c.id}>
                    <td className="mono">{c.name}</td>
                    <td className="mono muted">{c.image}</td>
                    <td className="num mono">{c.cpu_percent.toFixed(1)}%</td>
                    <td>
                      <span className="mem-cell">
                        <Meter value={c.memory_percent} />
                        <span className="mono">{formatBytes(c.memory_bytes)}</span>
                      </span>
                    </td>
                    <td>
                      {c.run_id ? (
                        <Link to={`/runs/${c.run_id}`}>{c.run_id.slice(0, 8)}</Link>
                      ) : (
                        "-"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {history.length > 1 && (
          <div className="res-charts">
            <LineChart
              label="Engine memory, recent refreshes"
              series={[
                {
                  id: "mem",
                  label: "Memory",
                  color: "var(--accent)",
                  points: history.map((p) => ({ x: p.t, y: p.mem })),
                },
              ]}
              xFormat={(x) => formatDuration(x)}
              yFormat={formatBytes}
            />
            <LineChart
              label="Engine CPU, recent refreshes"
              series={[
                {
                  id: "cpu",
                  label: "CPU (100% = one core)",
                  color: "var(--st-running)",
                  points: history.map((p) => ({ x: p.t, y: p.cpu })),
                },
              ]}
              xFormat={(x) => formatDuration(x)}
              yFormat={(y) => `${Math.round(y)}%`}
            />
          </div>
        )}
      </section>

      <div className="grid-2">
        <section className="card">
          <header className="card-head">
            <h2>Run duration</h2>
            <span className="muted">last {durationBars.length} finished runs</span>
          </header>
          <BarChart
            label="Duration of recent runs"
            bars={durationBars}
            yFormat={(y) => formatDuration(y)}
          />
        </section>
        <section className="card">
          <header className="card-head">
            <h2>Peak memory per run</h2>
            <span className="muted">from docker stats</span>
          </header>
          <BarChart label="Peak memory of recent runs" bars={memoryBars} yFormat={formatBytes} />
        </section>
      </div>

      <div className="grid-2">
        <section className="card">
          <header className="card-head">
            <h2>Sizing</h2>
            <span className="muted">what this setup needs</span>
          </header>
          <dl className="facts">
            <dt>Average duration</dt>
            <dd>{formatDuration(data?.totals.avg_duration_seconds)}</dd>
            <dt>Slowest 5% (p95)</dt>
            <dd>{formatDuration(data?.totals.p95_duration_seconds)}</dd>
            <dt>Average time queued</dt>
            <dd>{formatDuration(data?.totals.avg_queue_seconds)}</dd>
            <dt>Average peak memory</dt>
            <dd>{formatBytes(data?.totals.avg_peak_memory_bytes)}</dd>
            <dt>Largest peak memory</dt>
            <dd>{formatBytes(peak)}</dd>
            <dt>Concurrent runs</dt>
            <dd>{concurrency}</dd>
            <dt>Rough RAM needed</dt>
            <dd>
              <b>{formatBytes(suggested)}</b>
              <span className="muted"> = OpenPipe + largest peak x concurrent runs</span>
            </dd>
          </dl>
          <p className="field-desc">
            Measured on this machine only. Add headroom (20-30%) for the image cache and bursts.
          </p>
        </section>
        <section className="card">
          <header className="card-head">
            <h2>Docker disk usage</h2>
            <span className="muted">docker system df</span>
          </header>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th className="num">Total</th>
                  <th className="num">Active</th>
                  <th className="num">Size</th>
                  <th className="num">Reclaimable</th>
                </tr>
              </thead>
              <tbody>
                {data?.disk.map((d) => (
                  <tr key={d.type}>
                    <td>{d.type}</td>
                    <td className="num mono">{d.total}</td>
                    <td className="num mono">{d.active}</td>
                    <td className="num mono">{formatBytes(d.size_bytes)}</td>
                    <td className="num mono">
                      {formatBytes(d.reclaimable_bytes)}
                      {d.size_bytes > 0 && (
                        <span className="muted">
                          {" "}
                          ({percent(d.reclaimable_bytes / d.size_bytes)})
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {engine?.memory_total_bytes ? (
            <p className="field-desc">
              Engine VM memory: {formatBytes(engine.memory_total_bytes)} · root {engine.root_dir}
            </p>
          ) : null}
        </section>
      </div>
    </>
  );
}
