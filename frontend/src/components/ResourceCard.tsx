import { Cpu, MemoryStick } from "lucide-react";
import { useRunResources } from "../hooks/queries";
import { formatBytes, formatDuration } from "../lib/format";
import { LineChart } from "./Charts";

/** CPU and memory of the containers a run used, sampled from `docker stats` every ~2s. */
export function ResourceCard({ runId, active }: { runId: string; active: boolean }) {
  const { data } = useRunResources(runId, active);
  const samples = data?.samples ?? [];
  const summary = data?.summary;
  return (
    <section className="card" aria-label="Resource usage">
      <header className="card-head">
        <h2>Resources</h2>
        {summary ? (
          <span className="muted">
            {summary.scope === "engine"
              ? "whole Docker engine (GitLab runs are not labelled)"
              : "this run's containers"}
          </span>
        ) : (
          <span className="muted">{active ? "sampling..." : "no containers were measured"}</span>
        )}
      </header>
      {summary && (
        <div className="res-stats">
          <span>
            <MemoryStick size={14} aria-hidden /> Peak memory{" "}
            <b>{formatBytes(summary.peak_memory_bytes)}</b>
          </span>
          <span>
            <Cpu size={14} aria-hidden /> Peak CPU <b>{Math.round(summary.peak_cpu_percent)}%</b>
          </span>
          <span>
            Avg CPU <b>{Math.round(summary.avg_cpu_percent)}%</b>
          </span>
          <span>
            Containers <b>{summary.peak_containers}</b>
          </span>
        </div>
      )}
      {samples.length > 0 && (
        <div className="res-charts">
          <LineChart
            label="Memory over time"
            series={[
              {
                id: "mem",
                label: "Memory",
                color: "var(--accent)",
                points: samples.map((s) => ({ x: s.t, y: s.memory_bytes })),
              },
            ]}
            xFormat={(x) => formatDuration(x)}
            yFormat={formatBytes}
          />
          <LineChart
            label="CPU over time"
            series={[
              {
                id: "cpu",
                label: "CPU (100% = one core)",
                color: "var(--st-running)",
                points: samples.map((s) => ({ x: s.t, y: s.cpu_percent })),
              },
            ]}
            xFormat={(x) => formatDuration(x)}
            yFormat={(y) => `${Math.round(y)}%`}
          />
        </div>
      )}
    </section>
  );
}
