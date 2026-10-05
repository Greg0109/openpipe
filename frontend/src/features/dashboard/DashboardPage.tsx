import {
  Activity,
  CheckCircle2,
  FolderGit2,
  Gauge,
  Hourglass,
  ListChecks,
  Plus,
  Timer,
} from "lucide-react";
import { Link } from "react-router";
import { PageHeader } from "../../components/PageHeader";
import { ProviderIcon } from "../../components/ProviderIcon";
import { useRunDialog } from "../../components/RunDialog";
import { StatusDot, StatusPill } from "../../components/StatusPill";
import { Button, EmptyState, ErrorState, Skeleton } from "../../components/ui";
import { useRepositories, useRuns, useStats } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { useNow } from "../../hooks/useNow";
import { firstLine, formatDuration, liveDuration, percent, relativeTime } from "../../lib/format";
import { isActive, jobProgress } from "../../lib/status";
import { RunsTable, runSourceName } from "../runs/RunsTable";
import { DailyChart } from "./DailyChart";

function Kpi({
  icon,
  label,
  value,
  sub,
  tone,
}: {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  sub?: string;
  tone?: string;
}) {
  return (
    <div className={`kpi${tone ? ` kpi-${tone}` : ""}`}>
      <div className="kpi-icon">{icon}</div>
      <div className="kpi-body">
        <span className="kpi-label">{label}</span>
        <span className="kpi-value">{value}</span>
        {sub && <span className="kpi-sub">{sub}</span>}
      </div>
    </div>
  );
}

export function DashboardPage() {
  useDocumentTitle("Dashboard");
  const stats = useStats();
  const runs = useRuns({ limit: 30 });
  const repos = useRepositories();
  const openRun = useRunDialog();
  const items = runs.data?.items ?? [];
  const activeRuns = items.filter((r) => isActive(r.status));
  const now = useNow(activeRuns.length > 0);
  const s = stats.data;

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Local pipelines at a glance."
        actions={
          <Button variant="primary" onClick={() => openRun(null)}>
            <Plus size={14} /> New run
          </Button>
        }
      />

      <div className="kpis">
        {stats.isLoading ? (
          [0, 1, 2, 3].map((i) => <Skeleton key={i} height={84} radius={14} />)
        ) : stats.isError ? (
          <div className="kpis-error">
            <ErrorState
              error={stats.error}
              onRetry={() => stats.refetch()}
              title="Could not load stats"
            />
          </div>
        ) : (
          <>
            <Kpi
              icon={<ListChecks size={18} />}
              label="Total runs"
              value={s?.total_runs.toLocaleString()}
              sub="all time"
            />
            <Kpi
              icon={<CheckCircle2 size={18} />}
              label="Success rate"
              value={s?.total_runs ? percent(s.success_rate) : "-"}
              sub="finished runs"
              tone="success"
            />
            <Kpi
              icon={<Timer size={18} />}
              label="Avg duration"
              value={formatDuration(s?.avg_duration_seconds)}
              sub="per run"
            />
            <Kpi
              icon={<Activity size={18} />}
              label="Running / queued"
              value={
                <>
                  {s?.running ?? 0}
                  <span className="kpi-slash"> / </span>
                  {s?.queued ?? 0}
                </>
              }
              sub={(s?.running ?? 0) > 0 ? "live now" : "idle"}
              tone={(s?.running ?? 0) > 0 ? "running" : undefined}
            />
          </>
        )}
      </div>

      <div className="grid-2">
        <section className="card">
          <header className="card-head">
            <h2>Last 14 days</h2>
            <span className="muted">runs per day</span>
          </header>
          {s ? (
            s.by_day.length ? (
              <DailyChart data={s.by_day} />
            ) : (
              <EmptyState title="No data yet" icon={<Gauge size={20} />} />
            )
          ) : (
            <Skeleton height={200} />
          )}
        </section>

        <section className="card">
          <header className="card-head">
            <h2>Active runs</h2>
            <span className="muted">{activeRuns.length} in flight</span>
          </header>
          {activeRuns.length === 0 ? (
            <EmptyState icon={<Hourglass size={20} />} title="Nothing running">
              Active and queued pipelines show up here live.
            </EmptyState>
          ) : (
            <ul className="active-list">
              {activeRuns.map((r) => {
                const p = jobProgress(r.jobs);
                return (
                  <li key={r.id}>
                    <Link to={`/runs/${r.id}`} className="active-item">
                      <div className="active-top">
                        <StatusPill status={r.status} compact />
                        <span className="active-name">{runSourceName(r, repos.data)}</span>
                        <span className="muted mono">#{r.number}</span>
                        <span className="spacer" />
                        <span className="mono muted">
                          {formatDuration(liveDuration(r.started_at, null, null, now))}
                        </span>
                      </div>
                      <div className="active-msg">
                        {r.commit ? firstLine(r.commit.message) : r.trigger}
                      </div>
                      <div
                        className="progress"
                        role="progressbar"
                        aria-valuenow={Math.round(p * 100)}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-label="Job progress"
                      >
                        <span
                          style={{ width: `${Math.max(4, p * 100)}%` }}
                          className={r.status === "queued" ? "queued" : ""}
                        />
                      </div>
                      <div className="jobdots" aria-hidden>
                        {r.jobs.map((j) => (
                          <StatusDot key={j.id} status={j.status} />
                        ))}
                      </div>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>

      <section className="card flush">
        <header className="card-head pad">
          <h2>Recent runs</h2>
          <Link to="/runs" className="link">
            View all
          </Link>
        </header>
        {runs.isLoading ? (
          <div className="skeleton-list">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} height={44} />
            ))}
          </div>
        ) : runs.isError ? (
          <ErrorState
            error={runs.error}
            onRetry={() => runs.refetch()}
            title="Could not load runs"
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<ListChecks size={22} />}
            title="No runs yet"
            action={
              <Button variant="primary" onClick={() => openRun(null)}>
                Run a pipeline
              </Button>
            }
          >
            Add a repository or explore a URL, then run it locally.
          </EmptyState>
        ) : (
          <RunsTable runs={items.slice(0, 8)} repos={repos.data} />
        )}
      </section>

      <section className="card">
        <header className="card-head">
          <h2>Repositories</h2>
          <Link to="/repositories" className="link">
            Manage
          </Link>
        </header>
        {repos.isLoading ? (
          <Skeleton height={60} />
        ) : (repos.data ?? []).length === 0 ? (
          <EmptyState
            icon={<FolderGit2 size={22} />}
            title="No repositories"
            action={
              <Link className="btn btn-primary btn-md" to="/repositories?new=1">
                Add repository
              </Link>
            }
          >
            Follow a repository and OpenPipe runs its pipeline on every new commit.
          </EmptyState>
        ) : (
          <div className="repo-glance">
            {repos.data?.map((r) => {
              const last = items.find((x) => x.repository_id === r.id);
              return (
                <Link key={r.id} to={`/repositories/${r.id}`} className="glance">
                  <span className="glance-icon">
                    <ProviderIcon repo={r} size={18} />
                  </span>
                  <span className="glance-text">
                    <b>{r.name}</b>
                    <span className="muted">
                      {last ? relativeTime(last.created_at, now) : "no runs"}
                    </span>
                  </span>
                  {last ? <StatusDot status={last.status} /> : <span className="sdot" />}
                </Link>
              );
            })}
          </div>
        )}
      </section>
    </>
  );
}
