import { Folder, Link2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import type { FollowMode, Repository, RepositoryCreate } from "../api/types";
import { MapControl } from "../features/settings/fieldControls";
import { repoSlugFromUrl } from "../lib/format";
import { FolderPicker } from "./FolderPicker";
import { Button, Chip, Switch } from "./ui";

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
  const [showAdvanced, setShowAdvanced] = useState(
    Boolean(initial && (initial.workflows.length || Object.keys(initial.env).length)),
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
            <span>Workflow filter</span>
            <TagInput
              values={workflows}
              onChange={setWorkflows}
              placeholder="Workflow file or job name; empty = all"
              label="Add workflow"
            />
          </div>
          <label className="form-field">
            <span>Event</span>
            <input
              className="input mono"
              value={event}
              onChange={(e) => setEvent(e.target.value)}
            />
          </label>
          <div className="form-field">
            <span>Environment variables</span>
            <MapControl
              field={noField}
              value={env}
              onChange={(v) => setEnv(v as Record<string, string>)}
            />
          </div>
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
