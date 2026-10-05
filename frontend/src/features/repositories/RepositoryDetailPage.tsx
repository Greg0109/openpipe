import { ArrowLeft, Pencil, Play, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { PageHeader } from "../../components/PageHeader";
import { PipelineGraph } from "../../components/PipelineGraph";
import { ProviderIcon } from "../../components/ProviderIcon";
import { Button, EmptyState, ErrorState, Skeleton } from "../../components/ui";
import {
  useBranches,
  usePipeline,
  useRepositories,
  useRepository,
  useRuns,
} from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { relativeTime } from "../../lib/format";
import { PipelineWarnings } from "../explore/ExplorePage";
import { RunsTable } from "../runs/RunsTable";
import { BranchChips, FollowLabel, repoSource, useRepoActions } from "./RepositoriesPage";

export function RepositoryDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const repo = useRepository(id);
  const [ref, setRef] = useState("");
  const pipeline = usePipeline(id, ref || undefined);
  const branches = useBranches(id);
  const runs = useRuns({ repository_id: id, limit: 15 });
  const all = useRepositories();
  const actions = useRepoActions(() => navigate("/repositories"));
  useDocumentTitle(repo.data?.name ?? "Repository");

  if (repo.isLoading) return <Skeleton height={200} />;
  if (repo.isError || !repo.data)
    return (
      <ErrorState error={repo.error} title="Repository not found" onRetry={() => repo.refetch()} />
    );
  const r = repo.data;
  const syncing = actions.syncing === r.id;
  const def = pipeline.data;

  return (
    <>
      <PageHeader
        back={
          <Link to="/repositories" className="back-link">
            <ArrowLeft size={14} /> Repositories
          </Link>
        }
        title={
          <span className="run-title">
            <ProviderIcon repo={r} size={22} /> {r.name}
          </span>
        }
        subtitle={<span className="mono">{repoSource(r)}</span>}
        actions={
          <>
            <Button onClick={() => actions.sync(r)} loading={syncing}>
              <RefreshCw size={14} /> Sync now
            </Button>
            <Button onClick={() => actions.edit(r)}>
              <Pencil size={14} /> Edit
            </Button>
            <Button variant="danger" onClick={() => actions.remove(r)}>
              <Trash2 size={14} />
            </Button>
            <Button variant="primary" onClick={() => actions.run(r)}>
              <Play size={14} /> Run now
            </Button>
          </>
        }
      />
      <div className="meta-strip card">
        <div className="meta">
          <span className="meta-k">Branches</span>
          <span className="meta-v chips">
            <BranchChips repo={r} />
          </span>
        </div>
        <div className="meta">
          <span className="meta-k">Follow mode</span>
          <span className="meta-v">
            <FollowLabel repo={r} />
          </span>
        </div>
        <div className="meta">
          <span className="meta-k">Auto-run</span>
          <span className="meta-v">{r.auto_run ? "On" : "Off"}</span>
        </div>
        <div className="meta">
          <span className="meta-k">Last checked</span>
          <span className="meta-v">{relativeTime(r.last_checked_at)}</span>
        </div>
        <div className="meta">
          <span className="meta-k">Event</span>
          <span className="meta-v mono">{r.event}</span>
        </div>
      </div>

      <section className="card graph-card">
        <header className="card-head">
          <h2>Pipeline</h2>
          <select
            className="input select compact"
            aria-label="Branch to preview"
            value={ref}
            onChange={(e) => setRef(e.target.value)}
          >
            <option value="">Default branch</option>
            {branches.data?.map((b) => (
              <option key={b.name} value={b.name}>
                {b.name}
              </option>
            ))}
          </select>
        </header>
        {pipeline.isLoading ? (
          <Skeleton height={160} />
        ) : pipeline.isError ? (
          <ErrorState
            error={pipeline.error}
            title="No pipeline found"
            onRetry={() => pipeline.refetch()}
          />
        ) : def ? (
          <>
            <div className="chips file-chips">
              {def.files.map((f) => (
                <span key={f} className="chip mono">
                  {f}
                </span>
              ))}
            </div>
            <PipelineWarnings warnings={def.warnings} />
            <PipelineGraph
              jobs={def.jobs.map((j) => ({
                id: j.id,
                name: j.name,
                stage: j.stage,
                needs: j.needs,
                allow_failure: j.allow_failure,
                meta: j.image ?? j.when,
              }))}
              provider={def.provider}
              stages={def.stages}
            />
          </>
        ) : null}
      </section>

      <section className="card flush">
        <header className="card-head pad">
          <h2>Run history</h2>
          <Link className="link" to={`/runs?repo=${r.id}`}>
            View all
          </Link>
        </header>
        {runs.isLoading ? (
          <Skeleton height={80} />
        ) : (runs.data?.items.length ?? 0) === 0 ? (
          <EmptyState
            title="No runs yet"
            action={
              <Button variant="primary" onClick={() => actions.run(r)}>
                Run now
              </Button>
            }
          >
            This repository has not been run yet.
          </EmptyState>
        ) : (
          <RunsTable runs={runs.data?.items ?? []} repos={all.data} showRepo={false} />
        )}
      </section>
      {actions.dialogs}
    </>
  );
}
