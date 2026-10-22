import {
  ArrowLeft,
  Ban,
  Clock,
  GitBranch,
  GitCommitHorizontal,
  RotateCw,
  Trash2,
  User,
  Zap,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { LogViewer } from "../../components/LogViewer";
import { PageHeader } from "../../components/PageHeader";
import { PipelineGraph } from "../../components/PipelineGraph";
import { ResourceCard } from "../../components/ResourceCard";
import { StatusIcon, StatusPill } from "../../components/StatusPill";
import { Button, ConfirmDialog, ErrorState, Skeleton, useToast } from "../../components/ui";
import { useRepositories, useRun, useRunMutations } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { useNow } from "../../hooks/useNow";
import { useRunLogs } from "../../hooks/useRunStream";
import {
  firstLine,
  formatDateTime,
  formatDuration,
  liveDuration,
  relativeTime,
} from "../../lib/format";
import { isActive } from "../../lib/status";
import { runSourceName } from "./RunsTable";

export function RunDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const run = useRun(id);
  const repos = useRepositories();
  const logs = useRunLogs(id);
  const { cancel, retry, retryJobs, remove } = useRunMutations();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [noDeps, setNoDeps] = useState(false);
  const data = run.data;
  const active = data ? isActive(data.status) : false;
  const now = useNow(active);
  useDocumentTitle(data ? `Run #${data.number}` : "Run");

  const graphJobs = useMemo(
    () =>
      (data?.jobs ?? []).map((j) => ({
        id: j.id,
        name: j.name,
        stage: j.stage,
        needs: j.needs,
        status: j.status,
        duration_seconds:
          j.status === "running" ? liveDuration(j.started_at, null, null, now) : j.duration_seconds,
        meta:
          j.status === "running"
            ? formatDuration(liveDuration(j.started_at, null, null, now))
            : j.status === "pending"
              ? "waiting"
              : j.status === "skipped"
                ? "skipped"
                : formatDuration(j.duration_seconds),
      })),
    [data?.jobs, now],
  );
  const stages = useMemo(() => [...new Set((data?.jobs ?? []).map((j) => j.stage))], [data?.jobs]);

  if (run.isLoading) {
    return (
      <div className="stack-lg">
        <Skeleton height={44} width="50%" />
        <Skeleton height={220} />
        <Skeleton height={320} />
      </div>
    );
  }
  if (run.isError || !data) {
    return <ErrorState error={run.error} onRetry={() => run.refetch()} title="Run not found" />;
  }

  const sourceName = runSourceName(data, repos.data);
  const duration = liveDuration(data.started_at, data.finished_at, data.duration_seconds, now);
  const selectedJob = data.jobs.find((j) => j.id === selected) ?? null;
  const rerunJobs = (what: { jobs?: string[]; failed_only?: boolean }) =>
    retryJobs.mutate(
      { id: data.id, ...what, no_deps: noDeps },
      {
        onSuccess: (r) => {
          toast(`Run #${r.number} queued`, "success");
          navigate(`/runs/${r.id}`);
        },
        onError: (e) => toast(e.message, "error"),
      },
    );
  const progress = data.jobs.length
    ? data.jobs.filter((j) => !["pending", "running"].includes(j.status)).length
    : 0;

  return (
    <div className="run-detail">
      <PageHeader
        back={
          <Link to="/runs" className="back-link">
            <ArrowLeft size={14} /> Runs
          </Link>
        }
        title={
          <span className="run-title">
            <span>
              {data.repository_id ? (
                <Link to={`/repositories/${data.repository_id}`}>{sourceName}</Link>
              ) : (
                sourceName
              )}
              <span className="run-title-num"> #{data.number}</span>
            </span>
            <StatusPill status={data.status} />
          </span>
        }
        subtitle={
          (data.no_deps ? "Without dependencies · " : "") +
          (data.commit ? firstLine(data.commit.message) : (data.error ?? ""))
        }
        actions={
          <>
            {active && (
              <Button
                variant="danger"
                loading={cancel.isPending}
                onClick={() =>
                  cancel.mutate(data.id, { onError: (e) => toast(e.message, "error") })
                }
              >
                <Ban size={14} /> Cancel
              </Button>
            )}
            <Button
              loading={retry.isPending}
              onClick={() =>
                retry.mutate(data.id, {
                  onSuccess: (r) => {
                    toast(`Run #${r.number} queued`, "success");
                    navigate(`/runs/${r.id}`);
                  },
                  onError: (e) => toast(e.message, "error"),
                })
              }
            >
              <RotateCw size={14} /> Retry
            </Button>
            {!active &&
              (selectedJob ||
                data.jobs.some((j) => ["failed", "cancelled"].includes(j.status))) && (
                <label className="check-inline" title="Rerun the jobs without the jobs they need">
                  <input
                    type="checkbox"
                    checked={noDeps}
                    onChange={(e) => setNoDeps(e.target.checked)}
                  />
                  Without dependencies
                </label>
              )}
            {!active && data.jobs.some((j) => ["failed", "cancelled"].includes(j.status)) && (
              <Button
                loading={retryJobs.isPending}
                onClick={() => rerunJobs({ failed_only: true })}
              >
                <RotateCw size={14} /> Retry failed
              </Button>
            )}
            {!active && selectedJob && (
              <Button
                loading={retryJobs.isPending}
                onClick={() => rerunJobs({ jobs: [selectedJob.id] })}
              >
                <RotateCw size={14} /> Retry {selectedJob.name}
              </Button>
            )}
            {!active && (
              <Button variant="danger" onClick={() => setConfirmDelete(true)}>
                <Trash2 size={14} /> Delete
              </Button>
            )}
          </>
        }
      />
      <ConfirmDialog
        open={confirmDelete}
        title={`Delete run #${data.number}?`}
        message="The run, its logs and its resource samples are removed. This cannot be undone."
        busy={remove.isPending}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() =>
          remove.mutate(data.id, {
            onSuccess: () => {
              toast(`Deleted run #${data.number}`, "success");
              navigate("/runs");
            },
            onError: (e) => toast(e.message, "error"),
          })
        }
      />

      {data.error && (
        <div className="callout callout-bad" role="alert">
          <b>Run error.</b> {data.error}
        </div>
      )}

      <div className="meta-strip card">
        {data.commit && (
          <div className="meta">
            <span className="meta-k">
              <GitCommitHorizontal size={13} /> Commit
            </span>
            <span className="meta-v">
              <code>{data.commit.short_sha}</code>
            </span>
          </div>
        )}
        {data.source.ref && (
          <div className="meta">
            <span className="meta-k">
              <GitBranch size={13} /> Branch
            </span>
            <span className="meta-v">{data.source.ref}</span>
          </div>
        )}
        {data.commit && (
          <div className="meta">
            <span className="meta-k">
              <User size={13} /> Author
            </span>
            <span className="meta-v">{data.commit.author}</span>
          </div>
        )}
        <div className="meta">
          <span className="meta-k">
            <Zap size={13} /> Trigger
          </span>
          <span className="meta-v capitalize">{data.trigger}</span>
        </div>
        <div className="meta">
          <span className="meta-k">
            <Clock size={13} /> Duration
          </span>
          <span className="meta-v mono">{formatDuration(duration)}</span>
        </div>
        <div className="meta">
          <span className="meta-k">Started</span>
          <span className="meta-v" title={formatDateTime(data.started_at ?? data.created_at)}>
            {relativeTime(data.started_at ?? data.created_at, now)}
          </span>
        </div>
        <div className="meta">
          <span className="meta-k">Provider</span>
          <span className="meta-v capitalize">{data.provider}</span>
        </div>
      </div>

      <section className="card graph-card" aria-label="Pipeline graph">
        <header className="card-head">
          <h2>Pipeline</h2>
          <span className="muted">
            {progress}/{data.jobs.length} jobs finished
          </span>
        </header>
        {data.jobs.length === 0 ? (
          <div className="graph-empty muted">
            {active
              ? "Jobs appear once the pipeline is parsed..."
              : "No jobs were recorded for this run."}
          </div>
        ) : (
          <PipelineGraph
            jobs={graphJobs}
            provider={data.provider}
            stages={stages}
            selectedId={selected}
            onSelect={(jid) => setSelected((cur) => (cur === jid ? null : jid))}
          />
        )}
        {selectedJob && selectedJob.steps.length > 0 && (
          <ol className="steps-strip" aria-label={`Steps of ${selectedJob.name}`}>
            {selectedJob.steps.map((s, i) => (
              <li key={i} className={`step st-${s.status}`}>
                <StatusIcon status={s.status} size={13} />
                <span>{s.name}</span>
                <span className="muted mono">
                  {s.duration_seconds != null ? formatDuration(s.duration_seconds) : ""}
                </span>
              </li>
            ))}
          </ol>
        )}
      </section>

      <ResourceCard runId={data.id} active={active} />

      <LogViewer
        runId={data.id}
        lines={logs.lines}
        version={logs.version}
        jobs={data.jobs}
        selectedJob={selected}
        onSelectJob={setSelected}
        loading={logs.loading}
        live={logs.live && active}
      />
    </div>
  );
}
