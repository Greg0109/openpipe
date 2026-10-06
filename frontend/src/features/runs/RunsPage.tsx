import { ListChecks, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { PageHeader } from "../../components/PageHeader";
import { useRunDialog } from "../../components/RunDialog";
import {
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Skeleton,
  useToast,
} from "../../components/ui";
import { useRepositories, useRunMutations, useRuns } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { type AnyStatus, labelOf, RUN_STATUS_FILTERS } from "../../lib/status";
import { RunsTable } from "./RunsTable";

const PAGE = 25;

export function RunsPage() {
  useDocumentTitle("Runs");
  const [params, setParams] = useSearchParams();
  const repo = params.get("repo") ?? "";
  const status = params.get("status") ?? "";
  const page = Number(params.get("page") ?? 0);
  const repos = useRepositories();
  const runs = useRuns({
    repository_id: repo || undefined,
    status: status || undefined,
    limit: PAGE,
    offset: page * PAGE,
  });
  const openRun = useRunDialog();
  const toast = useToast();
  const { clear } = useRunMutations();
  const [clearing, setClearing] = useState(false);
  const finishedStatus = status && !["queued", "preparing", "running"].includes(status);
  const scope = [
    repo ? (repos.data?.find((r) => r.id === repo)?.name ?? repo) : "all repositories",
    status ? `status "${labelOf(status as AnyStatus)}"` : "any status",
  ].join(", ");

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    next.delete("page");
    setParams(next, { replace: true });
  };
  const total = runs.data?.total ?? 0;

  return (
    <>
      <PageHeader title="Runs" subtitle="Every pipeline execution, newest first." />
      <div className="filters">
        <select
          className="input select"
          aria-label="Filter by repository"
          value={repo}
          onChange={(e) => set("repo", e.target.value)}
        >
          <option value="">All repositories</option>
          {repos.data?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>
        {/* biome-ignore lint/a11y/useSemanticElements: styled segmented control */}
        <div className="seg" role="group" aria-label="Filter by status">
          <button type="button" className={!status ? "on" : ""} onClick={() => set("status", "")}>
            All
          </button>
          {RUN_STATUS_FILTERS.map((s) => (
            <button
              type="button"
              key={s}
              className={status === s ? "on" : ""}
              onClick={() => set("status", status === s ? "" : s)}
            >
              {labelOf(s)}
            </button>
          ))}
        </div>
        <Button
          variant="danger"
          disabled={total === 0 || (!!status && !finishedStatus)}
          onClick={() => setClearing(true)}
        >
          <Trash2 size={14} /> Clear history
        </Button>
      </div>
      <ConfirmDialog
        open={clearing}
        title="Clear run history?"
        confirmLabel="Delete runs"
        message={`Deletes every finished run (${scope}) with its logs and resource samples. Queued and running runs are kept. This cannot be undone.`}
        busy={clear.isPending}
        onCancel={() => setClearing(false)}
        onConfirm={() =>
          clear.mutate(
            { repository_id: repo || undefined, status: status || undefined },
            {
              onSuccess: (r) => {
                toast(`Deleted ${r.deleted} run${r.deleted === 1 ? "" : "s"}`, "success");
                setClearing(false);
                const next = new URLSearchParams(params);
                next.delete("page");
                setParams(next, { replace: true });
              },
              onError: (e) => toast(e.message, "error"),
            },
          )
        }
      />
      <div className="card flush">
        {runs.isLoading ? (
          <div className="skeleton-list">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} height={44} />
            ))}
          </div>
        ) : runs.isError ? (
          <ErrorState
            error={runs.error}
            onRetry={() => runs.refetch()}
            title="Could not load runs"
          />
        ) : runs.data && runs.data.items.length === 0 ? (
          <EmptyState
            icon={<ListChecks size={22} />}
            title={repo || status ? "No runs match these filters" : "No runs yet"}
            action={
              repo || status ? (
                <Button onClick={() => setParams({}, { replace: true })}>Clear filters</Button>
              ) : (
                <Button variant="primary" onClick={() => openRun(null)}>
                  Run a pipeline
                </Button>
              )
            }
          >
            {repo || status
              ? "Try a different repository or status."
              : "Runs appear here as soon as a pipeline is started."}
          </EmptyState>
        ) : (
          <RunsTable runs={runs.data?.items ?? []} repos={repos.data} />
        )}
      </div>
      {total > PAGE && (
        <div className="pager">
          <span className="muted">
            {page * PAGE + 1}-{Math.min(total, (page + 1) * PAGE)} of {total}
          </span>
          <Button size="sm" disabled={page === 0} onClick={() => set("page", String(page - 1))}>
            Previous
          </Button>
          <Button
            size="sm"
            disabled={(page + 1) * PAGE >= total}
            onClick={() => set("page", String(page + 1))}
          >
            Next
          </Button>
        </div>
      )}
    </>
  );
}
