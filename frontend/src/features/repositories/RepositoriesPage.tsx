import {
  Clock,
  FolderGit2,
  GitBranch,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Trash2,
  Users,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import type { Repository, Run } from "../../api/types";
import { PageHeader } from "../../components/PageHeader";
import { ProviderIcon } from "../../components/ProviderIcon";
import { useRunDialog } from "../../components/RunDialog";
import { StatusPill } from "../../components/StatusPill";
import {
  Button,
  Chip,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  IconButton,
  Skeleton,
  Switch,
  useToast,
} from "../../components/ui";
import { useRepoMutations, useRepositories, useRuns } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { relativeTime } from "../../lib/format";
import { RepositoryDialog } from "./RepositoryDialog";

export function repoSource(r: Repository): string {
  return r.kind === "git" ? (r.url ?? "") : (r.path ?? "");
}

export function BranchChips({ repo, max = 4 }: { repo: Repository; max?: number }) {
  if (repo.branches.includes("*")) return <Chip tone="accent">all branches</Chip>;
  return (
    <>
      {repo.branches.slice(0, max).map((b) => (
        <Chip key={b}>
          <GitBranch size={11} /> {b}
        </Chip>
      ))}
      {repo.branches.length > max && <Chip>+{repo.branches.length - max}</Chip>}
    </>
  );
}

export function FollowLabel({ repo }: { repo: Repository }) {
  return repo.follow_mode === "commits" ? (
    <span className="follow-label" title={repo.follow_authors.join(", ")}>
      <Users size={13} /> Only{" "}
      {repo.follow_authors.length ? repo.follow_authors.join(", ") : "my commits"}
    </span>
  ) : (
    <span className="follow-label">
      <GitBranch size={13} /> Every commit
    </span>
  );
}

/** Shared sync / run / edit / delete behaviour for a repository (cards and detail page). */
export function useRepoActions(onDeleted?: () => void) {
  const toast = useToast();
  const m = useRepoMutations();
  const openRun = useRunDialog();
  const [editing, setEditing] = useState<Repository | null>(null);
  const [deleting, setDeleting] = useState<Repository | null>(null);
  const sync = (r: Repository) =>
    m.sync.mutate(r.id, {
      onSuccess: (d) => toast(`Synced ${r.name}: ${d.branches.length} branches`, "success"),
      onError: (e) => toast(e.message, "error"),
    });
  const dialogs = (
    <>
      <RepositoryDialog
        open={!!editing}
        repo={editing ?? undefined}
        onClose={() => setEditing(null)}
      />
      <ConfirmDialog
        open={!!deleting}
        title={`Delete ${deleting?.name ?? "repository"}?`}
        message="The repository stops being followed. Existing runs are kept."
        busy={m.remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() =>
          deleting &&
          m.remove.mutate(deleting.id, {
            onSuccess: () => {
              toast(`Deleted ${deleting.name}`, "success");
              setDeleting(null);
              onDeleted?.();
            },
            onError: (e) => toast(e.message, "error"),
          })
        }
      />
    </>
  );
  return {
    sync,
    syncing: m.sync.isPending ? m.sync.variables : undefined,
    run: (r: Repository) => openRun(r),
    edit: setEditing,
    remove: setDeleting,
    toggleAuto: (r: Repository, v: boolean) =>
      m.update.mutate(
        { id: r.id, body: { auto_run: v } },
        { onError: (e) => toast(e.message, "error") },
      ),
    dialogs,
  };
}

function RepoCard({
  repo,
  latest,
  actions,
}: {
  repo: Repository;
  latest?: Run;
  actions: ReturnType<typeof useRepoActions>;
}) {
  const syncing = actions.syncing === repo.id;
  return (
    <article className="card repo-card">
      <header className="repo-card-head">
        <span className="repo-icon">
          <ProviderIcon repo={repo} size={20} />
        </span>
        <div className="repo-titles">
          <Link to={`/repositories/${repo.id}`} className="repo-name">
            {repo.name}
          </Link>
          <span className="repo-source mono" title={repoSource(repo)}>
            {repoSource(repo)}
          </span>
        </div>
        {latest ? (
          <StatusPill status={latest.status} compact />
        ) : (
          <span className="muted small">No runs</span>
        )}
      </header>
      <div className="chips">
        <BranchChips repo={repo} />
      </div>
      <div className="repo-meta">
        <FollowLabel repo={repo} />
        <span className="follow-label" title={repo.last_checked_at ?? "never"}>
          <Clock size={13} /> Checked {relativeTime(repo.last_checked_at)}
        </span>
      </div>
      <footer className="repo-card-foot">
        <div className="check small">
          <Switch
            checked={repo.auto_run}
            onChange={(v) => actions.toggleAuto(repo, v)}
            label={`Auto-run ${repo.name}`}
          />
          <span>Auto-run</span>
        </div>
        <span className="spacer" />
        <IconButton label="Sync now" onClick={() => actions.sync(repo)} disabled={syncing}>
          <RefreshCw size={15} className={syncing ? "spin" : ""} />
        </IconButton>
        <IconButton label="Edit" onClick={() => actions.edit(repo)}>
          <Pencil size={15} />
        </IconButton>
        <IconButton label="Delete" onClick={() => actions.remove(repo)} className="danger">
          <Trash2 size={15} />
        </IconButton>
        <Button size="sm" onClick={() => actions.run(repo)}>
          <Play size={13} /> Run
        </Button>
      </footer>
    </article>
  );
}

export function RepositoriesPage() {
  useDocumentTitle("Repositories");
  const repos = useRepositories();
  const runs = useRuns({ limit: 100 });
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();
  const actions = useRepoActions();

  useEffect(() => {
    if (params.get("new")) {
      setAdding(true);
      setParams({}, { replace: true });
    }
  }, [params, setParams]);

  const latest = useMemo(() => {
    const map = new Map<string, Run>();
    for (const r of runs.data?.items ?? [])
      if (r.repository_id && !map.has(r.repository_id)) map.set(r.repository_id, r);
    return map;
  }, [runs.data]);

  return (
    <>
      <PageHeader
        title="Repositories"
        subtitle="Sources OpenPipe follows and runs automatically."
        actions={
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={14} /> Add repository
          </Button>
        }
      />
      {repos.isLoading ? (
        <div className="cards">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={190} radius={14} />
          ))}
        </div>
      ) : repos.isError ? (
        <ErrorState
          error={repos.error}
          onRetry={() => repos.refetch()}
          title="Could not load repositories"
        />
      ) : repos.data?.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<FolderGit2 size={24} />}
            title="No repositories yet"
            action={
              <Button variant="primary" onClick={() => setAdding(true)}>
                <Plus size={14} /> Add your first repository
              </Button>
            }
          >
            Add a GitHub or GitLab URL, or a folder on this machine, and OpenPipe will run its
            pipeline on every new commit.
          </EmptyState>
        </div>
      ) : (
        <div className="cards">
          {repos.data?.map((r) => (
            <RepoCard key={r.id} repo={r} latest={latest.get(r.id)} actions={actions} />
          ))}
        </div>
      )}
      <RepositoryDialog
        open={adding}
        onClose={() => setAdding(false)}
        onSaved={(r) => navigate(`/repositories/${r.id}`)}
      />
      {actions.dialogs}
    </>
  );
}
