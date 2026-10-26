import { KeyRound, RotateCcw, Save, Wand2 } from "lucide-react";
import { useMemo, useState } from "react";
import type { SettingsField } from "../../api/types";
import { AwsLoginDialog } from "../../components/AwsLoginDialog";
import { PageHeader } from "../../components/PageHeader";
import { Button, ErrorState, Skeleton, useToast } from "../../components/ui";
import { useSaveSettings, useSettings } from "../../hooks/queries";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import { useSetupControls } from "../setup/SetupGate";
import { FieldRow } from "./fieldControls";

const AWS_PROFILE_KEY = "cloud.aws_profile";

const GROUP_ORDER = [
  "Docker",
  "Runner",
  "Git",
  "Cloud",
  "Watcher",
  "Paths",
  "Security",
  "Interface",
];
const HIDDEN = new Set(["setup.completed"]);

export function groupFields(fields: SettingsField[]): [string, SettingsField[]][] {
  const groups = new Map<string, SettingsField[]>();
  for (const f of fields) {
    if (HIDDEN.has(f.key)) continue;
    groups.set(f.group, [...(groups.get(f.group) ?? []), f]);
  }
  return [...groups.entries()].sort(([a], [b]) => {
    const ia = GROUP_ORDER.indexOf(a);
    const ib = GROUP_ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a.localeCompare(b);
  });
}

export function SettingsPage() {
  useDocumentTitle("Settings");
  const settings = useSettings();
  const save = useSaveSettings();
  const toast = useToast();
  const { openWizard } = useSetupControls();
  const [dirty, setDirty] = useState<Map<string, unknown>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [awsLoginOpen, setAwsLoginOpen] = useState(false);
  const groups = useMemo(() => groupFields(settings.data?.fields ?? []), [settings.data]);
  const [active, setActive] = useState<string | null>(null);
  const current = groups.find(([g]) => g === active) ? active : (groups[0]?.[0] ?? null);

  if (settings.isLoading) {
    return (
      <div className="stack-lg">
        <PageHeader title="Settings" />
        <Skeleton height={300} radius={14} />
      </div>
    );
  }
  if (settings.isError)
    return (
      <ErrorState
        error={settings.error}
        onRetry={() => settings.refetch()}
        title="Could not load settings"
      />
    );

  const restart = (settings.data?.fields ?? []).some((f) => dirty.has(f.key) && f.restart_required);
  const awsProfileField = settings.data?.fields.find((f) => f.key === AWS_PROFILE_KEY);
  const defaultAwsProfile = String(
    (dirty.has(AWS_PROFILE_KEY) ? dirty.get(AWS_PROFILE_KEY) : awsProfileField?.value) ?? "",
  );
  const set = (key: string, value: unknown) =>
    setDirty((prev) => {
      const next = new Map(prev);
      const field = settings.data?.fields.find((f) => f.key === key);
      if (
        field &&
        JSON.stringify(field.value) === JSON.stringify(value) &&
        field.type !== "password"
      )
        next.delete(key);
      else next.set(key, value);
      return next;
    });

  const onSave = () => {
    setError(null);
    save.mutate(Object.fromEntries(dirty), {
      onSuccess: () => {
        setDirty(new Map());
        toast("Settings saved", "success");
      },
      onError: (e) => setError(e.message),
    });
  };

  return (
    <>
      <PageHeader
        title="Settings"
        subtitle="Changes are stored as UI overrides; values set by environment variables are locked."
        actions={
          <Button onClick={openWizard}>
            <Wand2 size={14} /> Re-run setup wizard
          </Button>
        }
      />
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {groups.map(([g, fs]) => (
            <button
              key={g}
              type="button"
              className={`settings-tab${current === g ? " active" : ""}`}
              onClick={() => setActive(g)}
            >
              {g}
              {fs.some((f) => dirty.has(f.key)) && (
                <span className="dirty-dot" title="Unsaved changes" />
              )}
            </button>
          ))}
        </nav>
        <div className="settings-main">
          {groups
            .filter(([g]) => g === current)
            .map(([g, fs]) => (
              <section key={g} className="card" aria-label={g}>
                <header className="card-head">
                  <h2>{g}</h2>
                </header>
                <div className="fields">
                  {fs.map((f) => (
                    <FieldRow
                      key={f.key}
                      field={f}
                      value={dirty.has(f.key) ? dirty.get(f.key) : f.value}
                      dirty={dirty.has(f.key)}
                      onChange={(v) => set(f.key, v)}
                      onReset={() => set(f.key, f.default)}
                    />
                  ))}
                  {g === "Cloud" && (
                    <div className="field" data-field="cloud.aws_login">
                      <div className="field-info">
                        <span className="field-label">Log in to AWS</span>
                        <p className="field-desc">
                          Run a device-code AWS SSO login on the OpenPipe host right now (shows a
                          URL and code to approve from your phone), instead of SSHing in. Not a
                          persisted setting.
                        </p>
                      </div>
                      <div className="field-control">
                        <Button onClick={() => setAwsLoginOpen(true)}>
                          <KeyRound size={14} /> Log in to AWS
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              </section>
            ))}
        </div>
      </div>
      {dirty.size > 0 && (
        <aside className="savebar" aria-label="Unsaved changes">
          <div className="savebar-inner">
            <span>
              <b>{dirty.size}</b> unsaved {dirty.size === 1 ? "change" : "changes"}
              {restart && <span className="badge badge-warn">Restart required</span>}
            </span>
            {error && (
              <span className="form-error" role="alert">
                {error}
              </span>
            )}
            <span className="spacer" />
            <Button
              variant="ghost"
              onClick={() => {
                setDirty(new Map());
                setError(null);
              }}
            >
              <RotateCcw size={14} /> Discard
            </Button>
            <Button variant="primary" onClick={onSave} loading={save.isPending}>
              <Save size={14} /> Save changes
            </Button>
          </div>
        </aside>
      )}
      <AwsLoginDialog
        open={awsLoginOpen}
        onClose={() => setAwsLoginOpen(false)}
        defaultProfile={defaultAwsProfile}
      />
    </>
  );
}
