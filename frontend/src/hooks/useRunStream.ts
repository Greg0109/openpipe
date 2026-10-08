import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { withToken } from "../api/client";
import { api } from "../api/endpoints";
import { mergeRun } from "../api/events";
import type { LogLine, Run } from "../api/types";
import { LogStore } from "../lib/logs";

export interface RunLogs {
  lines: LogLine[];
  version: number;
  loading: boolean;
  error: string | null;
  live: boolean;
}

/** Initial log fetch + live SSE (`log`, `run`, `end`) for one run. Re-renders are batched per animation frame. */
export function useRunLogs(runId: string): RunLogs {
  const qc = useQueryClient();
  const storeRef = useRef<LogStore>(new LogStore());
  const [version, setVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState(false);

  useEffect(() => {
    const store = new LogStore();
    storeRef.current = store;
    setVersion(0);
    setLoading(true);
    setError(null);
    let disposed = false;
    let frame = 0;
    let pending: LogLine[] = [];
    let fetched = false;

    const flush = () => {
      frame = 0;
      if (pending.length && fetched) {
        store.add(pending);
        pending = [];
        setVersion((v) => v + 1);
      }
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(flush);
    };

    const source = new EventSource(withToken(`/api/runs/${runId}/events`));
    source.onopen = () => setLive(true);
    source.onerror = () => setLive(false);
    source.addEventListener("log", (ev) => {
      try {
        pending.push(JSON.parse((ev as MessageEvent).data) as LogLine);
        schedule();
      } catch {
        // ignore
      }
    });
    source.addEventListener("run", (ev) => {
      try {
        mergeRun(qc, JSON.parse((ev as MessageEvent).data) as Run);
      } catch {
        // ignore
      }
    });
    source.addEventListener("end", () => {
      setLive(false);
      source.close();
      qc.invalidateQueries({ queryKey: ["run", runId] });
      qc.invalidateQueries({ queryKey: ["runs"] });
      qc.invalidateQueries({ queryKey: ["stats"] });
    });

    api
      .runLogs(runId)
      .then((initial) => {
        if (disposed) return;
        store.add(initial);
        fetched = true;
        store.add(pending);
        pending = [];
        setVersion((v) => v + 1);
        setLoading(false);
      })
      .catch((e: Error) => {
        if (disposed) return;
        fetched = true;
        setError(e.message);
        setLoading(false);
      });

    return () => {
      disposed = true;
      if (frame) cancelAnimationFrame(frame);
      source.close();
    };
  }, [runId]);

  return { lines: storeRef.current.lines, version, loading, error, live };
}
