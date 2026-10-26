import { useCallback, useEffect, useRef, useState } from "react";
import { withToken } from "../api/client";
import { api } from "../api/endpoints";
import type { AwsLoginState } from "../api/types";
import { useAwsLoginMutations } from "./queries";

export interface AwsLoginLine {
  stream: "stdout" | "stderr" | "system";
  text: string;
}

export interface AwsLogin {
  status: AwsLoginState;
  profile: string;
  lines: AwsLoginLine[];
  deviceCode: string | null;
  verificationUrl: string | null;
  starting: boolean;
  cancelling: boolean;
  error: string | null;
  start: (profile?: string) => void;
  cancel: () => void;
}

/**
 * Device-code AWS SSO login: initial status + live SSE (`log`, `device_code`, `done`).
 *
 * Modeled on `useRunLogs`, but there is no `Run` object and no react-query cache to merge into: state lives only in
 * this hook. `active` gates the initial status fetch/reattach, so the dialog can pass its own `open` flag.
 */
export function useAwsLogin(active: boolean): AwsLogin {
  const [status, setStatus] = useState<AwsLoginState>("idle");
  const [profile, setProfile] = useState("");
  const [lines, setLines] = useState<AwsLoginLine[]>([]);
  const [deviceCode, setDeviceCode] = useState<string | null>(null);
  const [verificationUrl, setVerificationUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sourceRef = useRef<EventSource | null>(null);
  const { start: startMutation, cancel: cancelMutation } = useAwsLoginMutations();

  const attach = useCallback(() => {
    sourceRef.current?.close();
    let frame = 0;
    let pending: AwsLoginLine[] = [];
    const source = new EventSource(withToken("/api/settings/aws-login/events"));
    sourceRef.current = source;

    const flush = () => {
      frame = 0;
      if (pending.length) {
        setLines((current) => [...current, ...pending]);
        pending = [];
      }
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(flush);
    };

    source.addEventListener("log", (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data) as {
          stream: AwsLoginLine["stream"];
          line: string;
        };
        pending.push({ stream: data.stream, text: data.line });
        schedule();
      } catch {
        // ignore malformed events
      }
    });
    source.addEventListener("device_code", (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data) as { url: string; code: string };
        setVerificationUrl(data.url);
        setDeviceCode(data.code);
      } catch {
        // ignore malformed events
      }
    });
    source.addEventListener("done", (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data) as { state: AwsLoginState };
        setStatus(data.state);
      } catch {
        // ignore malformed events
      }
      source.close();
    });
  }, []);

  useEffect(() => {
    if (!active) return;
    let disposed = false;
    api
      .awsLoginStatus()
      .then((current) => {
        if (disposed) return;
        setStatus(current.state);
        setProfile(current.profile);
        if (current.url) setVerificationUrl(current.url);
        if (current.code) setDeviceCode(current.code);
        if (current.state === "running") attach();
      })
      .catch(() => {
        // best effort: the dialog still lets the user start a fresh login
      });
    return () => {
      disposed = true;
    };
  }, [active, attach]);

  useEffect(() => () => sourceRef.current?.close(), []);

  const start = useCallback(
    (requested?: string) => {
      setError(null);
      setLines([]);
      setDeviceCode(null);
      setVerificationUrl(null);
      startMutation.mutate(requested ?? "", {
        onSuccess: (current) => {
          setStatus(current.state);
          setProfile(current.profile);
          attach();
        },
        onError: (e) => setError(e instanceof Error ? e.message : String(e)),
      });
    },
    [attach, startMutation],
  );

  const cancel = useCallback(() => {
    cancelMutation.mutate(undefined, {
      onSuccess: (current) => setStatus(current.state),
      onError: (e) => setError(e instanceof Error ? e.message : String(e)),
    });
  }, [cancelMutation]);

  return {
    status,
    profile,
    lines,
    deviceCode,
    verificationUrl,
    starting: startMutation.isPending,
    cancelling: cancelMutation.isPending,
    error,
    start,
    cancel,
  };
}
