import { Play } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import type { Repository } from "../api/types";
import { useBranches, usePipeline, useRepositories, useRunMutations } from "../hooks/queries";
import { Button, Dialog, useToast } from "./ui";

type Opener = (repo?: Repository | null) => void;
const RunDialogContext = createContext<Opener>(() => {});
export const useRunDialog = () => useContext(RunDialogContext);

export function RunDialogProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<{ open: boolean; repo?: Repository | null }>({ open: false });
  const open = useCallback<Opener>((repo) => setState({ open: true, repo }), []);
  return (
    <RunDialogContext.Provider value={open}>
      {children}
      <RunDialog open={state.open} repo={state.repo} onClose={() => setState({ open: false })} />
    </RunDialogContext.Provider>
  );
}

function RunDialog({
  open,
  repo,
  onClose,
}: {
  open: boolean;
  repo?: Repository | null;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const toast = useToast();
  const repos = useRepositories();
  const { create } = useRunMutations();
  const [repoId, setRepoId] = useState("");
  const [ref, setRef] = useState("");
  const [workflow, setWorkflow] = useState("");
  const [job, setJob] = useState("");
  const [noDeps, setNoDeps] = useState(false);
  const [event, setEvent] = useState("");

  useEffect(() => {
    if (open) {
      setRepoId(repo?.id ?? "");
      setRef("");
      setWorkflow("");
      setJob("");
      setNoDeps(false);
      setEvent("");
    }
  }, [open, repo]);

  const selected = repos.data?.find((r) => r.id === repoId) ?? repo ?? null;
  const branches = useBranches(selected?.id ?? "", open && !!selected);
  const [settledRef, setSettledRef] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setSettledRef(ref.trim()), 400);
    return () => clearTimeout(t);
  }, [ref]);
  const pipeline = usePipeline(selected?.id ?? "", settledRef || undefined);
  const branchNames =
    branches.data?.map((b) => b.name) ?? selected?.branches.filter((b) => b !== "*") ?? [];
  const workflowNames = pipeline.data
    ? pipeline.data.provider === "github"
      ? pipeline.data.workflows.map((w) => w.file)
      : pipeline.data.jobs.map((j) => j.name)
    : [];

  const github = pipeline.data?.provider === "github";
  const jobChoices = (github ? (pipeline.data?.jobs ?? []) : []).filter(
    (j) => !workflow || j.id.startsWith(`${workflow}/`),
  );
  // GitLab: the "Job" select above is the job itself; GitHub needs a job chosen below.
  const canSkipDeps = github ? !!job : !!workflow;

  const declared =
    pipeline.data?.provider === "github"
      ? pipeline.data.workflows
          .filter((w) => !workflow || w.file === workflow)
          .flatMap((w) => w.events)
      : [];
  const events = [
    ...new Set([
      "push",
      "pull_request",
      "workflow_dispatch",
      ...declared,
      selected?.event ?? "push",
    ]),
  ];
  // Default to the repo's event, unless the selected workflows never declare it.
  const repoEvent = selected?.event ?? "push";
  const defaultEvent =
    declared.length > 0 && !declared.includes(repoEvent)
      ? (["push", "pull_request", "workflow_dispatch"].find((e) => declared.includes(e)) ??
        declared[0])
      : repoEvent;
  const chosenEvent = event || defaultEvent;

  const run = () => {
    if (!selected) return;
    create.mutate(
      {
        repository_id: selected.id,
        ref: ref || undefined,
        workflow: workflow || undefined,
        job: (github && job) || undefined,
        no_deps: (canSkipDeps && noDeps) || undefined,
        event: chosenEvent,
      },
      {
        onSuccess: (r) => {
          onClose();
          toast(`Run #${r.number} queued`, "success");
          navigate(`/runs/${r.id}`);
        },
        onError: (e) => toast(e.message, "error"),
      },
    );
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Run pipeline"
      description="Start a local run of a repository's CI definition."
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!selected} loading={create.isPending} onClick={run}>
            <Play size={14} /> Run now
          </Button>
        </>
      }
    >
      <div className="stack-lg">
        <label className="form-field">
          <span>Repository</span>
          <select
            className="input select"
            value={selected?.id ?? ""}
            onChange={(e) => setRepoId(e.target.value)}
            data-autofocus
          >
            <option value="" disabled>
              Choose a repository
            </option>
            {repos.data?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
        <label className="form-field">
          <span>Branch</span>
          <input
            className="input mono"
            list="run-branches"
            placeholder={
              selected?.branches[0] === "*"
                ? "default branch"
                : (selected?.branches[0] ?? "default branch")
            }
            value={ref}
            onChange={(e) => setRef(e.target.value)}
            disabled={!selected}
          />
          <datalist id="run-branches">
            {branchNames.map((b) => (
              <option key={b} value={b} />
            ))}
          </datalist>
        </label>
        <label className="form-field">
          <span>{pipeline.data?.provider === "gitlab" ? "Job" : "Workflow"}</span>
          <select
            className="input select"
            value={workflow}
            onChange={(e) => {
              setWorkflow(e.target.value);
              setJob("");
            }}
            disabled={!selected || pipeline.isFetching}
          >
            <option value="">{pipeline.isFetching ? "Loading..." : "All"}</option>
            {workflowNames.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
          {pipeline.isError && (
            <small className="form-error">
              Cannot read the pipeline on {settledRef || "the default branch"}:{" "}
              {pipeline.error.message}
            </small>
          )}
        </label>
        {github && (
          <label className="form-field">
            <span>Job</span>
            <select
              className="input select"
              value={job}
              onChange={(e) => setJob(e.target.value)}
              disabled={!selected || pipeline.isFetching}
            >
              <option value="">All</option>
              {jobChoices.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.id}
                </option>
              ))}
            </select>
          </label>
        )}
        <label
          className="check-inline"
          title="Run only the chosen job; the jobs it needs are not executed"
        >
          <input
            type="checkbox"
            checked={canSkipDeps && noDeps}
            disabled={!canSkipDeps}
            onChange={(e) => setNoDeps(e.target.checked)}
          />
          Without dependencies (the chosen job only)
        </label>
        {pipeline.data?.provider !== "gitlab" && (
          <label className="form-field">
            <span>Event</span>
            <select
              className="input select"
              value={chosenEvent}
              onChange={(e) => setEvent(e.target.value)}
              disabled={!selected}
            >
              {events.map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
    </Dialog>
  );
}
