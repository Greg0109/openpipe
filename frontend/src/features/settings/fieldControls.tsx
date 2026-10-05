import { Eye, EyeOff, Plus, X } from "lucide-react";
import { type JSX, useId, useState } from "react";
import type { SettingsField } from "../../api/types";
import { Switch } from "../../components/ui";

export interface ControlProps {
  field: SettingsField;
  value: unknown;
  onChange: (value: unknown) => void;
  disabled?: boolean;
  id?: string;
}

export function BoolControl({ field, value, onChange, disabled, id }: ControlProps) {
  return (
    <Switch
      id={id}
      checked={Boolean(value)}
      onChange={onChange}
      label={field.label}
      disabled={disabled}
    />
  );
}

export function IntControl({ field, value, onChange, disabled, id }: ControlProps) {
  return (
    <div className="input-group">
      <input
        id={id}
        type="number"
        className="input num"
        min={field.min}
        max={field.max}
        value={value === "" || value === undefined || value === null ? "" : String(value)}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))}
      />
      {field.unit && <span className="input-unit">{field.unit}</span>}
    </div>
  );
}

export function StringControl({ value, onChange, disabled, id }: ControlProps) {
  return (
    <input
      id={id}
      type="text"
      className="input"
      value={(value as string) ?? ""}
      disabled={disabled}
      spellCheck={false}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

export function PasswordControl({ field, value, onChange, disabled, id }: ControlProps) {
  const [shown, setShown] = useState(false);
  const typed = (value as string) ?? "";
  return (
    <div className="stack">
      <div className="input-group">
        <input
          id={id}
          type={shown ? "text" : "password"}
          className="input"
          value={typed}
          disabled={disabled}
          placeholder={field.is_set ? "•••••••• (unchanged)" : "Not set"}
          autoComplete="new-password"
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
        />
        <button
          type="button"
          className="input-addon"
          aria-label={shown ? "Hide value" : "Show value"}
          onClick={() => setShown((s) => !s)}
        >
          {shown ? <EyeOff size={14} /> : <Eye size={14} />}
        </button>
      </div>
      <span className={`hint${field.is_set ? " ok" : ""}`}>
        {field.is_set ? "A value is configured" : "Not configured"}
      </span>
    </div>
  );
}

export function SelectControl({ field, value, onChange, disabled, id }: ControlProps) {
  return (
    <select
      id={id}
      className="input select"
      value={(value as string) ?? ""}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    >
      {(field.options ?? []).map((o) => (
        <option key={o} value={o}>
          {o}
        </option>
      ))}
    </select>
  );
}

export function ListControl({ field, value, onChange, disabled, id }: ControlProps) {
  const items = Array.isArray(value) ? (value as string[]) : [];
  const [draft, setDraft] = useState("");
  const add = () => {
    const v = draft.trim();
    if (v && !items.includes(v)) onChange([...items, v]);
    setDraft("");
  };
  return (
    <div className="stack">
      {items.length > 0 && (
        <div className="chips">
          {items.map((item) => (
            <span className="chip" key={item}>
              <span>{item}</span>
              {!disabled && (
                <button
                  type="button"
                  aria-label={`Remove ${item}`}
                  onClick={() => onChange(items.filter((i) => i !== item))}
                >
                  <X size={12} />
                </button>
              )}
            </span>
          ))}
        </div>
      )}
      {!disabled && (
        <div className="input-group">
          <input
            id={id}
            className="input"
            value={draft}
            placeholder={`Add ${field.label.toLowerCase()}, press Enter`}
            spellCheck={false}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
          <button type="button" className="input-addon" aria-label="Add item" onClick={add}>
            <Plus size={14} />
          </button>
        </div>
      )}
    </div>
  );
}

export function MapControl({ value, onChange, disabled }: ControlProps) {
  const map = (
    value && typeof value === "object" ? (value as Record<string, string>) : {}
  ) as Record<string, string>;
  const entries = Object.entries(map);
  const [k, setK] = useState("");
  const [v, setV] = useState("");
  const keyId = useId();
  const add = () => {
    const key = k.trim();
    if (!key) return;
    onChange({ ...map, [key]: v });
    setK("");
    setV("");
  };
  return (
    <div className="stack">
      {entries.map(([key, val]) => (
        <div className="kv-row" key={key}>
          <code className="kv-key">{key}</code>
          <input
            className="input"
            aria-label={`Value of ${key}`}
            value={val}
            disabled={disabled}
            spellCheck={false}
            onChange={(e) => onChange({ ...map, [key]: e.target.value })}
          />
          {!disabled && (
            <button
              type="button"
              className="icon-btn"
              aria-label={`Remove ${key}`}
              onClick={() => {
                const next = { ...map };
                delete next[key];
                onChange(next);
              }}
            >
              <X size={14} />
            </button>
          )}
        </div>
      ))}
      {!disabled && (
        <div className="kv-row">
          <input
            id={keyId}
            className="input mono"
            placeholder="KEY"
            aria-label="New key"
            value={k}
            onChange={(e) => setK(e.target.value)}
            spellCheck={false}
          />
          <input
            className="input"
            placeholder="value"
            aria-label="New value"
            value={v}
            onChange={(e) => setV(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
            spellCheck={false}
          />
          <button type="button" className="icon-btn" aria-label="Add variable" onClick={add}>
            <Plus size={14} />
          </button>
        </div>
      )}
    </div>
  );
}

export const FIELD_CONTROLS: Record<SettingsField["type"], (props: ControlProps) => JSX.Element> = {
  string: StringControl,
  int: IntControl,
  bool: BoolControl,
  select: SelectControl,
  password: PasswordControl,
  list: ListControl,
  map: MapControl,
};

/** A settings field as a labelled row. Shared by the Settings page and the setup wizard. */
export function FieldRow({
  field,
  value,
  onChange,
  dirty,
  onReset,
}: {
  field: SettingsField;
  value: unknown;
  onChange: (value: unknown) => void;
  dirty?: boolean;
  onReset?: () => void;
}) {
  const Control = FIELD_CONTROLS[field.type];
  const id = useId();
  const stacked = field.type === "list" || field.type === "map";
  return (
    <div
      className={`field${stacked ? " stacked" : ""}${dirty ? " dirty" : ""}`}
      data-field={field.key}
    >
      <div className="field-info">
        <label htmlFor={id} className="field-label">
          {field.label}
          {field.locked && (
            <span className="badge badge-lock" title="Set through an environment variable">
              Locked by environment
            </span>
          )}
          {field.restart_required && (
            <span className="badge badge-warn" title="Takes effect after restarting OpenPipe">
              Restart required
            </span>
          )}
        </label>
        {field.description && <p className="field-desc">{field.description}</p>}
        <code className="field-key">{field.key}</code>
      </div>
      <div className="field-control">
        <Control id={id} field={field} value={value} onChange={onChange} disabled={field.locked} />
        {onReset &&
          !field.locked &&
          dirty !== undefined &&
          JSON.stringify(value) !== JSON.stringify(field.default) &&
          field.type !== "password" && (
            <button type="button" className="link-btn" onClick={onReset}>
              Reset to default
            </button>
          )}
      </div>
    </div>
  );
}
