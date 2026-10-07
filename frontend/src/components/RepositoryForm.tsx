import { Folder, Link2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api/endpoints";
import type {
  FollowMode,
  PipelineDefinition,
  RegistryLogin,
  Repository,
  RepositoryCreate,
} from "../api/types";
import { MapControl } from "../features/settings/fieldControls";
import { repoSlugFromUrl } from "../lib/format";
import { EnvFileDrop } from "./EnvFileDrop";
import { FolderPicker } from "./FolderPicker";
import { loginComplete, RegistryLogins } from "./RegistryLogins";
import { Button, Chip, Switch } from "./ui";

const COMMON_EVENTS = ["push", "pull_request", "workflow_dispatch", "release", "schedule"];

const DETECT_DELAY_MS = 700;
const COMPLETE_GIT_SOURCE = /^(https?:\/\/[^/\s]+\/\S+\/\S+|ssh:\/\/\S+|git@\S+:\S+\/\S+)$/;

const baseName = (file: string) => file.split("/").pop() ?? file;

/** Choose which workflow files (GitHub) or jobs (GitLab) run, and for which event. */
function PipelinePicker({
  kind,
  source,
  workflows,
  onWorkflows,
  event,
  onEvent,
}: {
  kind: "git" | "local";
  source: string;
  workflows: string[];
  onWorkflows: (v: string[]) => void;
  event: string;
  onEvent: (v: string) => void;
}) {
  const [def, setDef] = useState<PipelineDefinition | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const latest = useRef(0);

  const detect = async () => {
    if (!source) return;
    const ticket = ++latest.current;
    setBusy(true);
    setError(null);
    try {
      const found = await api.detect(kind === "git" ? { url: source } : { path: source });
      if (ticket === latest.current) setDef(found);
    } catch (e) {
      if (ticket === latest.current) setError((e as Error).message);
    } finally {
      if (ticket === latest.current) setBusy(false);
    }
  };

  // Detect as soon as the source looks complete, so the workflow choices appear without a click.
  useEffect(() => {
    setDef(null);
    setError(null);
    if (!source || (kind === "git" && !COMPLETE_GIT_SOURCE.test(source))) return;
    const timer = setTimeout(() => void detect(), DETECT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [kind, source]);

  const github = def?.provider === "github";
  const options = !def
    ? []
    : github
      ? def.workflows.map((w) => ({
          value: baseName(w.file),
          title: w.name,
          hint: w.events.join(", ") || "any event",
        }))
      : def.jobs.map((j) => ({ value: j.name, title: j.name, hint: j.stage }));
  const detectedEvents = github ? def.workflows.flatMap((w) => w.events) : [];
  const events = [...new Set([...COMMON_EVENTS, ...detectedEvents, event])];
  const toggle = (value: string) =>
    onWorkflows(
      workflows.includes(value) ? workflows.filter((w) => w !== value) : [...workflows, value],
    );

  return (
    <div className="form-field pipeline-picker">
      <div className="row-between">
        <span>{def && !github ? "Jobs to run" : "Workflow files to run"}</span>
        <button type="button" className="link-btn" onClick={detect} disabled={!source || busy}>
          {busy ? "Detecting..." : def ? "Re-detect" : "Detect from source"}
        </button>
      </div>
      {error && <p className="form-error">{error}</p>}
      {options.length > 0 && (
        <div className="chips">
          {options.map((o) => (
            <button
              type="button"
              key={o.value}
              className={`chip mono pick${workflows.includes(o.value) ? " on" : ""}`}
              aria-pressed={workflows.includes(o.value)}
              onClick={() => toggle(o.value)}
              title={o.title}
            >
              {o.value}
              <span className="chip-hint">{o.hint}</span>
            </button>
          ))}
        </div>
      )}
      <p className="field-desc">
        {workflows.length
          ? `Only: ${workflows.join(", ")}.`
          : "Nothing selected: every workflow that matches the event runs."}
      </p>
      <TagInput
        values={workflows.filter((w) => !options.some((o) => o.value === w))}
        onChange={(extra) =>
          onWorkflows([...workflows.filter((w) => options.some((o) => o.value === w)), ...extra])
        }
        placeholder="Or type a file name / job, press Enter"
        label="Add workflow"
      />
      {(!def || github) && (
        <label className="form-field">
          <span>Event</span>
          <select className="input select" value={event} onChange={(e) => onEvent(e.target.value)}>
            {events.map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
          <span className="field-desc">
            Jobs guarded by <code>if: github.event_name == '...'</code> only run for that event.
          </span>
        </label>
      )}
    </div>
  );
}

const noField = {
  key: "env",
  group: "",
  label: "env",
  description: "",
  type: "map",
  value: {},
  default: {},
  locked: false,
} as const;

function TagInput({
  values,
  onChange,
  placeholder,
  label,
}: {
  values: string[];
  onChange: (v: string[]) => void;
  placeholder: string;
  label: string;
}) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const v = draft.trim();
    if (v && !values.includes(v)) onChange([...values, v]);
    setDraft("");
  };
  return (
    <div className="stack">
      {values.length > 0 && (
        <div className="chips">
          {values.map((v) => (
            <Chip key={v} onRemove={() => onChange(values.filter((x) => x !== v))}>
              {v === "*" ? "all branches" : v}
            </Chip>
          ))}
        </div>
      )}
      <input
        className="input"
        aria-label={label}
        placeholder={placeholder}
        value={draft}
        spellCheck={false}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={add}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            add();
          }
        }}
      />
    </div>
  );
}

export function RepositoryForm({
  initial,
  onSubmit,
  onCancel,
  submitLabel = "Save repository",
  busy,
  error,
  compact,
}: {
  initial?: Repository;
  onSubmit: (values: Partial<RepositoryCreate>) => void;
  onCancel?: () => void;
  submitLabel?: string;
  busy?: boolean;
  error?: string | null;
  compact?: boolean;
}) {
  const [kind, setKind] = useState<"git" | "local">(initial?.kind ?? "git");
  const [url, setUrl] = useState(initial?.url ?? "");
  const [path, setPath] = useState(initial?.path ?? "");
  const [browsing, setBrowsing] = useState(false);
  const [name, setName] = useState(initial?.name ?? "");
  const [branches, setBranches] = useState<string[]>(initial?.branches ?? ["main"]);
  const [mode, setMode] = useState<FollowMode>(initial?.follow_mode ?? "branches");
  const [authors, setAuthors] = useState<string[]>(initial?.follow_authors ?? []);
  const [autoRun, setAutoRun] = useState(initial?.auto_run ?? true);
  const [workflows, setWorkflows] = useState<string[]>(initial?.workflows ?? []);
  const [event, setEvent] = useState(initial?.event ?? "push");
  const [env, setEnv] = useState<Record<string, string>>(initial?.env ?? {});
  const [envCommands, setEnvCommands] = useState(initial?.env_commands.join("\n") ?? "");
  const [skipActions, setSkipActions] = useState(initial?.skip_actions.join("\n") ?? "");
  const [registries, setRegistries] = useState<RegistryLogin[]>(initial?.registries ?? []);
  const [showAdvanced, setShowAdvanced] = useState(
    Boolean(
      initial &&
        (Object.keys(initial.env).length ||
          initial.env_commands.length ||
          initial.skip_actions.length ||
          initial.registries.length),
    ),
  );
  const allBranches = branches.includes("*");
  const source = kind === "git" ? url.trim() : path.trim();
  const derivedName =
    name.trim() ||
    (kind === "git" ? repoSlugFromUrl(url) : path.split("/").filter(Boolean).pop() || "");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!source) return;
    onSubmit({
      name: derivedName,
      kind,
      url: kind === "git" ? source : null,
      path: kind === "local" ? source : null,
      branches: branches.length ? branches : ["main"],
      follow_mode: mode,
      follow_authors: mode === "commits" ? authors : [],
      auto_run: autoRun,
      workflows,
      event: event.trim() || "push",
      env,
      registries: registries.filter(loginComplete),
      env_commands: envCommands
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
      skip_actions: skipActions
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
    });
  };

  return (
    <form className={`repo-form${compact ? " compact" : ""}`} onSubmit={submit}>
      <div className="seg" role="tablist" aria-label="Source type">
        <button
          type="button"
          role="tab"
          aria-selected={kind === "git"}
          className={kind === "git" ? "on" : ""}
          onClick={() => setKind("git")}
          disabled={!!initial}
        >
          <Link2 size={14} /> Git URL
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={kind === "local"}
          className={kind === "local" ? "on" : ""}
          onClick={() => setKind("local")}
          disabled={!!initial}
        >
          <Folder size={14} /> Local folder
        </button>
      </div>

      {kind === "git" ? (
        <label className="form-field">
          <span>Repository URL</span>
          <input
            className="input mono"
            placeholder="https://github.com/owner/repo.git"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            spellCheck={false}
            data-autofocus
            disabled={!!initial}
            required
          />
        </label>
      ) : (
        <div className="form-field">
          <span>Folder</span>
          <div className="input-group">
            <input
              className="input mono"
              placeholder="/projects/my-repo"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              spellCheck={false}
              aria-label="Folder path"
              disabled={!!initial}
              required
            />
            {!initial && (
              <Button size="sm" onClick={() => setBrowsing((b) => !b)}>
                {browsing ? "Hide browser" : "Browse"}
              </Button>
            )}
          </div>
          {browsing && (
            <FolderPicker
              value={path}
              onPick={(p) => {
                setPath(p);
                setBrowsing(false);
              }}
            />
          )}
        </div>
      )}

      <label className="form-field">
        <span>Display name</span>
        <input
          className="input"
          placeholder={derivedName || "Derived from the source"}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>

      <div className="form-field">
        <span>Branches to follow</span>
        <div className="row-between">
          <div className="check">
            <Switch
              checked={allBranches}
              onChange={(v) => setBranches(v ? ["*"] : ["main"])}
              label="All branches"
            />
            <span>All remote branches</span>
          </div>
        </div>
        {!allBranches && (
          <TagInput
            values={branches}
            onChange={setBranches}
            placeholder="Add a branch and press Enter"
            label="Add branch"
          />
        )}
      </div>

      <div className="form-field">
        <span>Follow mode</span>
        <div className="seg">
          <button
            type="button"
            aria-pressed={mode === "branches"}
            className={mode === "branches" ? "on" : ""}
            onClick={() => setMode("branches")}
          >
            Every commit on followed branches
          </button>
          <button
            type="button"
            aria-pressed={mode === "commits"}
            className={mode === "commits" ? "on" : ""}
            onClick={() => setMode("commits")}
          >
            Only my commits
          </button>
        </div>
        {mode === "commits" && (
          <TagInput
            values={authors}
            onChange={setAuthors}
            placeholder="Author email or name, press Enter"
            label="Add author"
          />
        )}
      </div>

      <div className="form-field row-between">
        <div>
          <span>Auto-run</span>
          <p className="field-desc">Trigger a run when the watcher sees a new commit.</p>
        </div>
        <Switch checked={autoRun} onChange={setAutoRun} label="Auto-run" />
      </div>

      <PipelinePicker
        kind={kind}
        source={source}
        workflows={workflows}
        onWorkflows={setWorkflows}
        event={event}
        onEvent={setEvent}
      />

      <button
        type="button"
        className="link-btn"
        onClick={() => setShowAdvanced((s) => !s)}
        aria-expanded={showAdvanced}
      >
        {showAdvanced ? "Hide advanced options" : "Advanced options"}
      </button>
      {showAdvanced && (
        <div className="advanced">
          <div className="form-field">
            <span>Environment variables</span>
            <EnvFileDrop env={env} onChange={setEnv} />
            <MapControl
              field={noField}
              value={env}
              onChange={(v) => setEnv(v as Record<string, string>)}
            />
          </div>
          <RegistryLogins value={registries} onChange={setRegistries} />
          <label className="form-field">
            <span>Environment commands (one per line, run on the host before each run)</span>
            <textarea
              value={envCommands}
              onChange={(e) => setEnvCommands(e.target.value)}
              rows={3}
              spellCheck={false}
              placeholder="aws configure export-credentials --profile sploro --format env"
              data-testid="env-commands"
            />
            <small>Output is read as KEY=value lines; the Environment variables above win.</small>
          </label>
          <label className="form-field">
            <span>
              Skip actions (one per line, steps removed from the run's copy of the workflows)
            </span>
            <textarea
              value={skipActions}
              onChange={(e) => setSkipActions(e.target.value)}
              rows={2}
              spellCheck={false}
              placeholder="aws-actions/configure-aws-credentials"
              data-testid="skip-actions"
            />
            <small>
              For steps that cannot work locally. Exporting AWS credentials in a registry login
              skips the AWS action by itself.
            </small>
          </label>
        </div>
      )}

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="form-actions">
        {onCancel && (
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
        <Button variant="primary" type="submit" loading={busy} disabled={!source}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
