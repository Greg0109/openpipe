import { GitBranch, GitCommitHorizontal, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import type { Repository, Run } from "../../api/types";
import { StatusPill } from "../../components/StatusPill";
import { ConfirmDialog, IconButton, useToast } from "../../components/ui";
import { useRunMutations } from "../../hooks/queries";
import { useNow } from "../../hooks/useNow";
import {
  firstLine,
  formatDuration,
  liveDuration,
  relativeTime,
  repoSlugFromUrl,
} from "../../lib/format";
import { isActive } from "../../lib/status";

export function runSourceName(run: Run, repos?: Repository[]): string {
  const repo = repos?.find((r) => r.id === run.repository_id);
  if (repo) return repo.name;
  if (run.source.url) return repoSlugFromUrl(run.source.url);
  if (run.source.label) return run.source.label;
  if (run.source.path) return run.source.path.split("/").filter(Boolean).pop() ?? run.source.path;
  return "ad-hoc run";
}

export function RunsTable({
  runs,
  repos,
  showRepo = true,
}: {
  runs: Run[];
  repos?: Repository[];
  showRepo?: boolean;
}) {
  const navigate = useNavigate();
  const now = useNow(runs.some((r) => isActive(r.status)));
  const toast = useToast();
  const { remove } = useRunMutations();
  const [deleting, setDeleting] = useState<Run | null>(null);
  return (
    <div className="table-wrap">
      <ConfirmDialog
        open={!!deleting}
        title={`Delete run #${deleting?.number ?? ""}?`}
        message="The run, its logs and its resource samples are removed. This cannot be undone."
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() =>
          deleting &&
          remove.mutate(deleting.id, {
            onSuccess: () => {
              toast(`Deleted run #${deleting.number}`, "success");
              setDeleting(null);
            },
            onError: (e) => toast(e.message, "error"),
          })
        }
      />
      <table className="table runs-table">
        <thead>
          <tr>
            <th>Status</th>
            <th>Run</th>
            <th className="hide-md">Branch</th>
            <th className="hide-sm">Commit</th>
            <th className="num">Duration</th>
            <th className="num">When</th>
            <th aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const dur = liveDuration(run.started_at, run.finished_at, run.duration_seconds, now);
            return (
              <tr key={run.id} className="clickable" onClick={() => navigate(`/runs/${run.id}`)}>
                <td>
                  <StatusPill status={run.status} />
                </td>
                <td className="cell-main">
                  <Link
                    to={`/runs/${run.id}`}
                    className="row-link"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span className="run-num">#{run.number}</span>
                    {showRepo && <span className="run-repo">{runSourceName(run, repos)}</span>}
                  </Link>
                  <span className="run-msg">
                    {run.commit ? firstLine(run.commit.message) : (run.error ?? run.trigger)}
                  </span>
                </td>
                <td className="hide-md">
                  {run.source.ref && (
                    <span className="ref">
                      <GitBranch size={12} aria-hidden /> {run.source.ref}
                    </span>
                  )}
                </td>
                <td className="hide-sm">
                  {run.commit && (
                    <span className="commit">
                      <GitCommitHorizontal size={13} aria-hidden />
                      <code>{run.commit.short_sha}</code>
                      <span className="muted">{run.commit.author}</span>
                    </span>
                  )}
                </td>
                <td className="num mono">{formatDuration(dur)}</td>
                <td className="num muted" title={run.created_at}>
                  {relativeTime(run.created_at, now)}
                </td>
                <td className="num">
                  {!isActive(run.status) && (
                    <IconButton
                      label="Delete run"
                      className="danger"
                      onClick={(e) => {
                        e.stopPropagation();
                        setDeleting(run);
                      }}
                    >
                      <Trash2 size={14} />
                    </IconButton>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
