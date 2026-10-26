import { Copy, ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";
import { useAwsLogin } from "../hooks/useAwsLogin";
import { Button, Dialog, useToast } from "./ui";

const RESULT_LABEL: Record<string, string> = {
  ok: "Logged in.",
  failed: "Login failed — see the output below.",
  cancelled: "Cancelled.",
  timed_out: "Timed out waiting for approval.",
};

/** AWS SSO device-code login, opened from the Cloud settings group. Runs on the OpenPipe host/container itself. */
export function AwsLoginDialog({
  open,
  onClose,
  defaultProfile,
}: {
  open: boolean;
  onClose: () => void;
  defaultProfile: string;
}) {
  const toast = useToast();
  const login = useAwsLogin(open);
  const [profile, setProfile] = useState(defaultProfile);

  useEffect(() => {
    if (open) setProfile(login.profile || defaultProfile);
  }, [open]);

  const running = login.status === "running";
  const done = !running && login.status !== "idle";

  const copyCode = async () => {
    if (!login.deviceCode) return;
    try {
      await navigator.clipboard.writeText(login.deviceCode);
      toast("Code copied", "success");
    } catch {
      toast("Could not copy the code", "error");
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Log in to AWS"
      description={`Runs aws sso login --profile ${profile || "default"} --use-device-code on the OpenPipe host.`}
      size="md"
      footer={
        running ? (
          <>
            <Button variant="ghost" onClick={onClose}>
              Close (keeps running)
            </Button>
            <Button variant="danger" loading={login.cancelling} onClick={login.cancel}>
              Cancel login
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose}>
              Close
            </Button>
            <Button variant="primary" loading={login.starting} onClick={() => login.start(profile)}>
              Start login
            </Button>
          </>
        )
      }
    >
      <div className="stack-lg">
        {!running && !done && (
          <label className="form-field">
            <span>Profile</span>
            <input
              className="input"
              value={profile}
              placeholder={defaultProfile || "default"}
              spellCheck={false}
              onChange={(e) => setProfile(e.target.value)}
            />
          </label>
        )}

        {(running || done) && (
          <>
            {login.deviceCode ? (
              <div className="device-code-block">
                <div className="device-code">{login.deviceCode}</div>
                <div className="action-row">
                  <Button variant="secondary" onClick={() => void copyCode()}>
                    <Copy size={14} /> Copy code
                  </Button>
                  {login.verificationUrl && (
                    <a
                      className="btn btn-primary btn-md"
                      href={login.verificationUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <ExternalLink size={14} /> Open verification page
                    </a>
                  )}
                </div>
              </div>
            ) : (
              <p className="muted">Waiting for the device code…</p>
            )}

            {done && (
              <p className={login.status === "ok" ? "ok" : "form-error"}>
                {RESULT_LABEL[login.status] ?? login.status}
              </p>
            )}

            <div
              className="logs-body mono"
              style={{ height: 220, padding: "var(--s-2) var(--s-3)" }}
            >
              {login.lines.length === 0 ? (
                <div className="logs-placeholder">No output yet</div>
              ) : (
                login.lines.map((line, i) => (
                  <div
                    key={i}
                    className={`lrow${line.stream === "stderr" ? " err" : ""}${line.stream === "system" ? " sys" : ""}`}
                  >
                    {line.text}
                  </div>
                ))
              )}
            </div>
          </>
        )}

        {login.error && <p className="form-error">{login.error}</p>}
      </div>
    </Dialog>
  );
}
