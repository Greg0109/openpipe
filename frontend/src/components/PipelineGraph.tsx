import { useMemo } from "react";
import type { JobStatus, Provider } from "../api/types";
import { formatDuration } from "../lib/format";
import { type GraphJobInput, layoutPipeline } from "../lib/graph";
import { toneOf } from "../lib/status";
import { StatusIcon } from "./StatusPill";

export interface GraphJob extends GraphJobInput {
  status?: JobStatus;
  duration_seconds?: number | null;
  allow_failure?: boolean;
  meta?: string | null;
}

export function PipelineGraph({
  jobs,
  provider,
  stages,
  selectedId,
  onSelect,
  emptyLabel = "No jobs to display",
}: {
  jobs: GraphJob[];
  provider?: Provider;
  stages?: string[];
  selectedId?: string | null;
  onSelect?: (id: string) => void;
  emptyLabel?: string;
}) {
  const layout = useMemo(
    () => layoutPipeline(jobs, { provider, stages }),
    [jobs, provider, stages],
  );
  const statusOf = useMemo(() => new Map(jobs.map((j) => [j.id, j.status])), [jobs]);
  if (jobs.length === 0) return <div className="graph-empty muted">{emptyLabel}</div>;

  return (
    <div className="graph-scroll">
      <div
        className="graph"
        style={{ width: layout.width, height: layout.height }}
        data-mode={layout.mode}
      >
        <svg className="graph-edges" width={layout.width} height={layout.height} aria-hidden>
          {layout.edges.map((e) => {
            const from = statusOf.get(e.from);
            const to = statusOf.get(e.to);
            const tone = from ? toneOf(from) : "queued";
            const flowing = to === "running";
            const active = selectedId === e.from || selectedId === e.to;
            return (
              <g
                key={e.id}
                className={`edge st-${tone}${flowing ? " flowing" : ""}${active ? " active" : ""}`}
              >
                <path d={e.d} className="edge-base" />
                {flowing && <path d={e.d} className="edge-flow" />}
              </g>
            );
          })}
        </svg>
        {layout.headers.map((h) => (
          <div
            key={h.label}
            className={`graph-head ${layout.mode}`}
            style={{ left: h.x, top: h.y, width: h.width }}
          >
            <span>{h.label}</span>
          </div>
        ))}
        {layout.nodes.map((n) => {
          const status = n.job.status;
          const tone = status ? toneOf(status) : "none";
          return (
            <button
              key={n.id}
              type="button"
              className={`gnode st-${tone}${selectedId === n.id ? " selected" : ""}${status === "running" ? " running" : ""}`}
              style={{ left: n.x, top: n.y, width: n.width, height: n.height }}
              onClick={() => onSelect?.(n.id)}
              aria-pressed={selectedId === n.id}
              aria-label={`${n.job.name}${status ? `, ${status}` : ""}`}
              data-job-id={n.id}
            >
              <span className="gnode-icon">
                {status ? <StatusIcon status={status} size={16} /> : <span className="gnode-dot" />}
              </span>
              <span className="gnode-text">
                <span className="gnode-name">{n.job.name}</span>
                <span className="gnode-meta">
                  {n.job.meta ??
                    (n.job.duration_seconds != null ? formatDuration(n.job.duration_seconds) : "")}
                  {n.job.allow_failure ? " · may fail" : ""}
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
