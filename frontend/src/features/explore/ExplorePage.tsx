import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Folder, Link2, Play, Telescope } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../../api/endpoints";
import type { PipelineDefinition } from "../../api/types";
import { FolderPicker } from "../../components/FolderPicker";
import { PageHeader } from "../../components/PageHeader";
import { PipelineGraph } from "../../components/PipelineGraph";
import { Button, EmptyState, ErrorState, useToast } from "../../components/ui";
import { useRunMutations } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { pluralize } from "../../lib/format";

export function PipelineWarnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <div className="callout callout-warn" role="note">
      <AlertTriangle size={15} />
      <ul>
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

export function ExplorePage() {
  useDocumentTitle("Explore");
  const navigate = useNavigate();
  const toast = useToast();
  const { create } = useRunMutations();
  const [kind, setKind] = useState<"git" | "local">("git");
  const [url, setUrl] = useState("");
  const [path, setPath] = useState("");
  const [ref, setRef] = useState("");
  const [browsing, setBrowsing] = useState(false);
  const [target, setTarget] = useState<{ url?: string; path?: string; ref?: string } | null>(null);
  const detect = useMutation({ mutationFn: api.detect });

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const body =
      kind === "git"
        ? { url: url.trim(), ref: ref.trim() || undefined }
        : { path: path.trim(), ref: ref.trim() || undefined };
    if (!(body as { url?: string }).url && !(body as { path?: string }).path) return;
    setTarget(body);
    detect.mutate(body);
  };

  const def: PipelineDefinition | undefined = detect.data;
  const run = () =>
    target &&
    create.mutate(target, {
      onSuccess: (r) => {
        toast(`Run #${r.number} queued`, "success");
        navigate(`/runs/${r.id}`);
      },
      onError: (e) => toast(e.message, "error"),
    });

  return (
    <>
      <PageHeader
        title="Explore"
        subtitle="Preview the pipeline of any GitHub URL or local folder, then run it once."
      />
      <form className="card explore-form" onSubmit={submit}>
        <div className="seg" role="tablist" aria-label="Source type">
          <button
            type="button"
            role="tab"
            aria-selected={kind === "git"}
            className={kind === "git" ? "on" : ""}
            onClick={() => setKind("git")}
          >
            <Link2 size={14} /> Git URL
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={kind === "local"}
            className={kind === "local" ? "on" : ""}
            onClick={() => setKind("local")}
          >
            <Folder size={14} /> Local folder
          </button>
        </div>
        <div className="explore-row">
          {kind === "git" ? (
            <input
              className="input mono grow"
              aria-label="Repository URL"
              placeholder="https://github.com/owner/repo"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              spellCheck={false}
            />
          ) : (
            <div className="input-group grow">
              <input
                className="input mono"
                aria-label="Folder path"
                placeholder="/projects/my-repo"
                value={path}
                onChange={(e) => setPath(e.target.value)}
                spellCheck={false}
              />
              <Button size="sm" onClick={() => setBrowsing((b) => !b)}>
                {browsing ? "Hide" : "Browse"}
              </Button>
            </div>
          )}
          <input
            className="input mono ref-input"
            aria-label="Branch"
            placeholder="branch (optional)"
            value={ref}
            onChange={(e) => setRef(e.target.value)}
            spellCheck={false}
          />
          <Button
            variant="primary"
            type="submit"
            loading={detect.isPending}
            disabled={kind === "git" ? !url.trim() : !path.trim()}
          >
            <Telescope size={14} /> Detect
          </Button>
        </div>
        {kind === "local" && browsing && (
          <FolderPicker
            value={path}
            onPick={(p) => {
              setPath(p);
              setBrowsing(false);
            }}
          />
        )}
      </form>

      {detect.isError && (
        <ErrorState error={detect.error} title="Detection failed" onRetry={() => submit()} />
      )}
      {!def && !detect.isError && !detect.isPending && (
        <div className="card">
          <EmptyState icon={<Telescope size={24} />} title="Nothing explored yet">
            Paste a repository URL or pick a folder to see its jobs, stages and any warnings before
            you run it.
          </EmptyState>
        </div>
      )}
      {detect.isPending && (
        <div className="card">
          <EmptyState
            icon={<Telescope size={24} className="pulse" />}
            title="Detecting pipeline..."
          >
            Cloning remote sources can take a few seconds.
          </EmptyState>
        </div>
      )}
      {def && !detect.isPending && (
        <section className="card graph-card">
          <header className="card-head">
            <div>
              <h2>
                {def.provider === "github" ? "GitHub Actions" : "GitLab CI"}{" "}
                <span className="muted">
                  &middot; {pluralize(def.jobs.length, "job")} in{" "}
                  {pluralize(def.stages.length, def.provider === "github" ? "workflow" : "stage")}
                </span>
              </h2>
              <div className="chips file-chips">
                {def.files.map((f) => (
                  <span key={f} className="chip mono">
                    {f}
                  </span>
                ))}
              </div>
            </div>
            <Button variant="primary" onClick={run} loading={create.isPending}>
              <Play size={14} /> Run
            </Button>
          </header>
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
        </section>
      )}
    </>
  );
}
