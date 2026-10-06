import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CircleDashed,
  Container,
  FolderGit2,
  RefreshCw,
  Rocket,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import type { SettingsField } from "../../api/types";
import { Logo } from "../../components/Logo";
import { RepositoryForm } from "../../components/RepositoryForm";
import { Button, Skeleton } from "../../components/ui";
import {
  useRepoMutations,
  useRepositories,
  useSaveSettings,
  useSettings,
  useSetupStatus,
  useSystem,
} from "../../hooks/queries";
import { FieldRow } from "../settings/fieldControls";
import { STEP_IDS, STEP_KEYS, STEP_LABELS, type StepId } from "./steps";

function Callout({
  tone = "info",
  children,
}: {
  tone?: "info" | "warn" | "ok";
  children: ReactNode;
}) {
  return <div className={`callout callout-${tone}`}>{children}</div>;
}

export function SetupWizard({
  onDismiss,
  onFinished,
}: {
  onDismiss: () => void;
  onFinished: () => void;
}) {
  const qc = useQueryClient();
  const [stepIndex, setStepIndex] = useState(0);
  const stepId: StepId = STEP_IDS[stepIndex];
  const settings = useSettings();
  const save = useSaveSettings();
  const system = useSystem();
  const status = useSetupStatus();
  const repos = useRepositories();
  const repoMutations = useRepoMutations();

  const [dirty, setDirty] = useState<Map<string, unknown>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [repoError, setRepoError] = useState<string | null>(null);
  const [addingRepo, setAddingRepo] = useState(false);

  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, []);

  const byKey = useMemo(
    () => new Map((settings.data?.fields ?? []).map((f) => [f.key, f])),
    [settings.data],
  );
  const valueFor = (f: SettingsField) => (dirty.has(f.key) ? dirty.get(f.key) : f.value);
  const setValue = (key: string, value: unknown) =>
    setDirty((prev) => new Map(prev).set(key, value));

  async function persist(keys: string[]): Promise<boolean> {
    const patch: Record<string, unknown> = {};
    for (const key of keys)
      if (dirty.has(key) && !byKey.get(key)?.locked) patch[key] = dirty.get(key);
    if (Object.keys(patch).length === 0) return true;
    try {
      await save.mutateAsync(patch);
      setDirty((prev) => {
        const next = new Map(prev);
        for (const k of Object.keys(patch)) next.delete(k);
        return next;
      });
      setError(null);
      return true;
    } catch (e) {
      setError((e as Error).message || "Could not save these settings");
      return false;
    }
  }

  const goTo = (i: number) => {
    setError(null);
    setStepIndex(Math.max(0, Math.min(STEP_IDS.length - 1, i)));
  };

  async function next() {
    if (!(await persist(STEP_KEYS[stepId] ?? []))) return;
    goTo(stepIndex + 1);
  }

  async function finish() {
    setDirty((p) => new Map(p).set("setup.completed", true));
    try {
      await save.mutateAsync({ "setup.completed": true });
      await qc.invalidateQueries({ queryKey: ["setup"] });
      onFinished();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const fields = (keys: string[]) => {
    if (settings.isLoading) return <Skeleton height={64} />;
    const present = keys.map((k) => byKey.get(k)).filter((f): f is SettingsField => !!f);
    if (present.length === 0)
      return <p className="muted">These settings are not available on this server version.</p>;
    return (
      <div className="fields">
        {present.map((f) => (
          <FieldRow
            key={f.key}
            field={f}
            value={valueFor(f)}
            dirty={dirty.has(f.key)}
            onChange={(v) => setValue(f.key, v)}
          />
        ))}
      </div>
    );
  };

  const mode = String(
    valueFor(byKey.get("docker.mode") ?? ({ key: "", value: "auto" } as SettingsField)),
  );
  const sys = system.data;
  const last = stepIndex === STEP_IDS.length - 1;

  return (
    <div className="wizard-shell" role="dialog" aria-modal="true" aria-label="Setup wizard">
      <div className="wizard-card">
        <div className="wizard-head">
          <Logo size={34} />
          <div className="wizard-heading">
            <h1>Set up OpenPipe</h1>
            <p>A few quick steps so pipelines can run on this machine.</p>
          </div>
          <button type="button" className="wizard-skip" onClick={onDismiss}>
            Skip for now
          </button>
        </div>

        <ol className="wizard-steps" aria-label="Setup steps">
          {STEP_IDS.map((id, i) => (
            <li key={id}>
              <button
                type="button"
                className={`wizard-dot${i === stepIndex ? " active" : ""}${i < stepIndex ? " done" : ""}`}
                aria-current={i === stepIndex ? "step" : undefined}
                onClick={() => goTo(i)}
              >
                <span className="wizard-num">
                  {i < stepIndex ? <Check size={11} strokeWidth={3} /> : i + 1}
                </span>
                <span className="wizard-label">{STEP_LABELS[id]}</span>
              </button>
            </li>
          ))}
        </ol>

        <div className="wizard-body">
          {stepId === "welcome" && (
            <div className="wizard-panel">
              <h2>Welcome</h2>
              <p>
                OpenPipe runs your <b>GitHub Actions</b> and <b>GitLab CI</b> pipelines locally,
                inside a container that can start containers of its own. Point it at a repository
                and it will follow your branches, run every commit and keep the logs.
              </p>
              <ul className="wizard-list">
                <li>
                  <Container size={15} /> Check the Docker engine
                </li>
                <li>
                  <FolderGit2 size={15} /> Configure Git access and where code lives
                </li>
                <li>
                  <Rocket size={15} /> Add your first repository and tune the runner
                </li>
              </ul>
              <p className="wizard-note">
                Everything is saved to the same settings the Settings page edits; change any of it
                later.
              </p>
            </div>
          )}

          {stepId === "docker" && (
            <div className="wizard-panel">
              <h2>Docker engine</h2>
              <p>Pipelines run in containers, so OpenPipe needs a working Docker engine.</p>
              <div
                className={`engine-card ${sys ? (sys.docker.available ? "ok" : "bad") : ""}`}
                aria-live="polite"
              >
                {!sys ? (
                  <Skeleton height={20} width="60%" />
                ) : sys.docker.available ? (
                  <>
                    <span className="engine-badge ok">
                      <Check size={14} /> Engine reachable
                    </span>
                    <span className="muted">
                      Docker {sys.docker.version} in <b>{sys.docker.mode}</b> mode
                    </span>
                  </>
                ) : (
                  <>
                    <span className="engine-badge bad">Engine unavailable</span>
                    <span className="muted">
                      {sys.docker.error ?? "No Docker engine responded."}
                    </span>
                  </>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => system.refetch()}
                  loading={system.isFetching}
                >
                  <RefreshCw size={13} /> Re-check
                </Button>
              </div>
              {fields(STEP_KEYS.docker ?? [])}
              {mode === "dind" && (
                <Callout tone="warn">
                  <b>dind</b> starts <code>dockerd</code> inside the container, which requires{" "}
                  <code>privileged: true</code> and a volume on <code>/var/lib/docker</code> to
                  cache images.
                  <pre>
                    {
                      "docker run --privileged -v openpipe-docker:/var/lib/docker -p 1234:1234 openpipe"
                    }
                  </pre>
                </Callout>
              )}
              {mode === "socket" && (
                <Callout>
                  <b>socket</b> uses the host engine. Mount the socket; jobs then run as siblings on
                  the host.
                  <pre>{"-v /var/run/docker.sock:/var/run/docker.sock"}</pre>
                </Callout>
              )}
              {mode === "auto" && (
                <Callout>
                  <b>auto</b> uses <code>/var/run/docker.sock</code> when present and responding,
                  otherwise starts <code>dockerd</code>.
                </Callout>
              )}
            </div>
          )}

          {stepId === "git" && (
            <div className="wizard-panel">
              <h2>Git &amp; GitHub</h2>
              <p>
                A token is only needed for private repositories. The identity is used by pipelines
                that commit.
              </p>
              {sys && (
                <div className="chips tools">
                  {Object.entries(sys.tools).map(([name, v]) => (
                    <span key={name} className={`chip ${v ? "chip-ok" : "chip-bad"}`}>
                      {name.replace(/_/g, "-")} {v ?? "missing"}
                    </span>
                  ))}
                </div>
              )}
              {fields(STEP_KEYS.git ?? [])}
            </div>
          )}

          {stepId === "cloud" && (
            <div className="wizard-panel">
              <h2>Cloud logins</h2>
              <p>
                Optional. Private package registries (AWS CodeArtifact, Google Artifact Registry,
                Azure Artifacts) need a token that OpenPipe fetches on the host with{" "}
                <code>aws</code>, <code>gcloud</code> or <code>az</code> before each run. Set the
                default profile here (e.g. your AWS SSO profile), run{" "}
                <code>aws sso login --profile &lt;name&gt;</code> on the host, then add registry
                logins per repository.
              </p>
              {fields(STEP_KEYS.cloud ?? [])}
            </div>
          )}

          {stepId === "workspace" && (
            <div className="wizard-panel">
              <h2>Workspace</h2>
              <p>Where checkouts are stored, and which folders local repositories may live in.</p>
              {fields(STEP_KEYS.workspace ?? [])}
              {sys && (
                <dl className="resolved">
                  <dt>Workspace (resolved)</dt>
                  <dd>
                    <code>{sys.workspace_dir}</code>
                  </dd>
                  <dt>State (resolved)</dt>
                  <dd>
                    <code>{sys.state_dir}</code>
                  </dd>
                  <dt>Local roots (resolved)</dt>
                  <dd>
                    {sys.local_roots.map((r) => (
                      <code key={r}>{r}</code>
                    ))}
                  </dd>
                </dl>
              )}
            </div>
          )}

          {stepId === "repositories" && (
            <div className="wizard-panel">
              <h2>Repositories</h2>
              <p>
                Add the first repository now, or skip and do it later from the Repositories page.
              </p>
              {(repos.data?.length ?? 0) > 0 && (
                <ul className="added-repos">
                  {repos.data?.map((r) => (
                    <li key={r.id}>
                      <Check size={14} className="ok" /> <b>{r.name}</b>
                      <span className="muted">{r.url ?? r.path}</span>
                    </li>
                  ))}
                </ul>
              )}
              {!addingRepo && (repos.data?.length ?? 0) > 0 ? (
                <Button onClick={() => setAddingRepo(true)}>Add another repository</Button>
              ) : (
                <RepositoryForm
                  compact
                  submitLabel="Add repository"
                  busy={repoMutations.create.isPending}
                  error={repoError}
                  onSubmit={(values) =>
                    repoMutations.create.mutate(values, {
                      onSuccess: () => {
                        setRepoError(null);
                        setAddingRepo(false);
                      },
                      onError: (e) => setRepoError(e.message),
                    })
                  }
                />
              )}
            </div>
          )}

          {stepId === "runner" && (
            <div className="wizard-panel">
              <h2>Runner</h2>
              <p>
                How many pipelines run at once, how long they may take, and the image used for{" "}
                <code>ubuntu-latest</code>.
              </p>
              {fields(STEP_KEYS.runner ?? [])}
            </div>
          )}

          {stepId === "finish" && (
            <div className="wizard-panel">
              <h2>All set</h2>
              <p>Here is where things stand.</p>
              <ul className="checklist">
                {(
                  [
                    ["docker", "Docker engine reachable"],
                    ["git", "Git identity configured"],
                    ["workspace", "Workspace ready"],
                    ["repositories", "At least one repository added"],
                  ] as const
                ).map(([key, label]) => {
                  const ok = status.data?.steps[key];
                  return (
                    <li key={key} className={ok ? "ok" : "todo"}>
                      {ok ? <Check size={15} /> : <CircleDashed size={15} />}
                      <span>{label}</span>
                      {!ok && <span className="muted">can be finished later</span>}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
        </div>

        <div className="wizard-foot">
          <Button variant="ghost" onClick={() => goTo(stepIndex - 1)} disabled={stepIndex === 0}>
            <ArrowLeft size={14} /> Back
          </Button>
          <span className="wizard-progress">
            Step {stepIndex + 1} of {STEP_IDS.length}
          </span>
          {last ? (
            <Button variant="primary" onClick={finish} loading={save.isPending}>
              <Rocket size={14} /> Finish setup
            </Button>
          ) : (
            <Button variant="primary" onClick={next} loading={save.isPending}>
              {stepIndex === 0 ? "Get started" : "Continue"} <ArrowRight size={14} />
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
