import { Plus, Trash2 } from "lucide-react";
import type { RegistryLogin, RegistryProvider } from "../api/types";
import { Switch } from "./ui";

const PROVIDERS: Record<RegistryProvider, { label: string; cli: string; variable: string }> = {
  "aws-codeartifact": { label: "AWS CodeArtifact", cli: "aws", variable: "CODEARTIFACT_TOKEN" },
  "gcp-artifact-registry": {
    label: "Google Artifact Registry",
    cli: "gcloud",
    variable: "GCP_ARTIFACT_TOKEN",
  },
  "azure-artifacts": { label: "Azure Artifacts", cli: "az", variable: "AZURE_ARTIFACTS_TOKEN" },
};

const PROFILE_HINT: Record<RegistryProvider, string> = {
  "aws-codeartifact": "AWS profile (blank = Settings → Cloud)",
  "gcp-artifact-registry": "gcloud account (blank = Settings → Cloud)",
  "azure-artifacts": "Azure subscription (blank = Settings → Cloud)",
};

export const blankLogin = (provider: RegistryProvider): RegistryLogin => ({
  provider,
  variable: "",
  profile: "",
  region: "",
  domain: "",
  domain_owner: "",
  export_credentials: false,
});

/** A login is complete when its provider-specific required fields are filled. */
export const loginComplete = (l: RegistryLogin) =>
  l.provider !== "aws-codeartifact" || Boolean(l.domain.trim() && l.domain_owner.trim());

/** Package-registry logins: a token is fetched on the host (aws / gcloud / az) before every run. */
export function RegistryLogins({
  value,
  onChange,
}: {
  value: RegistryLogin[];
  onChange: (value: RegistryLogin[]) => void;
}) {
  const patch = (i: number, changes: Partial<RegistryLogin>) =>
    onChange(value.map((l, j) => (j === i ? { ...l, ...changes } : l)));

  return (
    <div className="form-field">
      <span>Registry logins</span>
      <p className="field-desc">
        Fetch a registry token on the host before each run (needs a valid CLI login, e.g.{" "}
        <code>aws sso login</code>). Profiles can be set once in Settings → Cloud.
      </p>
      {value.map((login, i) => {
        const meta = PROVIDERS[login.provider];
        return (
          <fieldset key={i} className="registry-login">
            <div className="row-between">
              <strong>{meta.label}</strong>
              <button
                type="button"
                className="icon-btn"
                aria-label={`Remove ${meta.label}`}
                onClick={() => onChange(value.filter((_, j) => j !== i))}
              >
                <Trash2 size={14} />
              </button>
            </div>
            {login.provider === "aws-codeartifact" && (
              <>
                <input
                  value={login.domain}
                  onChange={(e) => patch(i, { domain: e.target.value })}
                  placeholder="Domain (e.g. sploro)"
                  aria-label="CodeArtifact domain"
                />
                <input
                  value={login.domain_owner}
                  onChange={(e) => patch(i, { domain_owner: e.target.value })}
                  placeholder="Domain owner (12-digit AWS account id)"
                  aria-label="CodeArtifact domain owner"
                  inputMode="numeric"
                />
                <input
                  value={login.region}
                  onChange={(e) => patch(i, { region: e.target.value })}
                  placeholder="Region (blank = Settings → Cloud)"
                  aria-label="AWS region"
                />
              </>
            )}
            <input
              value={login.profile}
              onChange={(e) => patch(i, { profile: e.target.value })}
              placeholder={PROFILE_HINT[login.provider]}
              aria-label="Profile"
            />
            <input
              value={login.variable}
              onChange={(e) => patch(i, { variable: e.target.value })}
              placeholder={`Variable (default ${meta.variable})`}
              aria-label="Token variable"
            />
            {login.provider === "aws-codeartifact" && (
              <div className="row-between">
                <p className="field-desc">
                  Also export the profile's AWS credentials (for configure-aws-credentials / aws
                  steps).
                </p>
                <Switch
                  checked={login.export_credentials}
                  onChange={(v) => patch(i, { export_credentials: v })}
                  label="Export AWS credentials"
                />
              </div>
            )}
          </fieldset>
        );
      })}
      <div className="row-between">
        {(Object.keys(PROVIDERS) as RegistryProvider[]).map((provider) => (
          <button
            key={provider}
            type="button"
            className="link-btn"
            onClick={() => onChange([...value, blankLogin(provider)])}
          >
            <Plus size={13} /> {PROVIDERS[provider].label}
          </button>
        ))}
      </div>
    </div>
  );
}
