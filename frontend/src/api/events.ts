/** SSE plumbing: connection state store + global event stream merged into the react-query cache. */
import type { QueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { withToken } from "./client";
import type { Run } from "./types";

export type ConnectionState = "connecting" | "live" | "offline";

let state: ConnectionState = "connecting";
const listeners = new Set<() => void>();

function setState(next: ConnectionState) {
  if (state === next) return;
  state = next;
  for (const l of listeners) l();
}

export function useConnectionState(): ConnectionState {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => state,
    () => "connecting" as ConnectionState,
  );
}

/** Merge a run snapshot into every cache that holds runs. */
export function mergeRun(qc: QueryClient, run: Run): void {
  qc.setQueryData<Run>(["run", run.id], run);
  qc.setQueriesData<{ items: Run[]; total: number }>({ queryKey: ["runs"] }, (old) => {
    if (!old) return old;
    const idx = old.items.findIndex((r) => r.id === run.id);
    if (idx === -1) return old;
    const items = old.items.slice();
    items[idx] = run;
    return { ...old, items };
  });
}

/** Opens `/api/events`; returns a disposer. Reconnect is handled by EventSource itself, we refetch on re-open. */
export function connectGlobalEvents(qc: QueryClient): () => void {
  let source: EventSource | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let hadError = false;
  let disposed = false;

  const refresh = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      qc.invalidateQueries({ queryKey: ["runs"] });
      qc.invalidateQueries({ queryKey: ["stats"] });
    }, 250);
  };

  const open = () => {
    if (disposed) return;
    setState("connecting");
    source = new EventSource(withToken("/api/events"));
    source.onopen = () => {
      setState("live");
      if (hadError) {
        hadError = false;
        qc.invalidateQueries();
      }
    };
    source.onerror = () => {
      hadError = true;
      setState("offline");
      if (source?.readyState === EventSource.CLOSED) {
        source.close();
        setTimeout(open, 3000);
      }
    };
    source.addEventListener("run", (ev) => {
      try {
        mergeRun(qc, JSON.parse((ev as MessageEvent).data) as Run);
      } catch {
        // ignore malformed event
      }
      refresh();
    });
  };
  open();
  return () => {
    disposed = true;
    clearTimeout(timer);
    source?.close();
  };
}
