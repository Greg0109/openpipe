import type { JobStatus, RunStatus } from "../api/types";

export type AnyStatus = RunStatus | JobStatus;
export type Tone = "success" | "failed" | "running" | "queued" | "cancelled" | "skipped";

const TONES: Record<AnyStatus, Tone> = {
  queued: "queued",
  pending: "queued",
  preparing: "running",
  running: "running",
  success: "success",
  failed: "failed",
  error: "failed",
  cancelled: "cancelled",
  skipped: "skipped",
};

const LABELS: Record<AnyStatus, string> = {
  queued: "Queued",
  pending: "Pending",
  preparing: "Preparing",
  running: "Running",
  success: "Success",
  failed: "Failed",
  error: "Error",
  cancelled: "Cancelled",
  skipped: "Skipped",
};

/** Statuses offered by the runs filter, in display order. */
export const RUN_STATUS_FILTERS: RunStatus[] = [
  "running",
  "queued",
  "success",
  "failed",
  "skipped",
  "cancelled",
  "error",
];

export function toneOf(status: AnyStatus): Tone {
  return TONES[status] ?? "skipped";
}

export function labelOf(status: AnyStatus): string {
  return LABELS[status] ?? status;
}

/** A run that has not finished yet. */
export function isActive(status: RunStatus): boolean {
  return status === "queued" || status === "preparing" || status === "running";
}

const FINISHED: JobStatus[] = ["success", "failed", "skipped", "cancelled"];

/** Fraction (0..1) of jobs that reached a final state. */
export function jobProgress(jobs: { status: JobStatus }[]): number {
  if (jobs.length === 0) return 0;
  return jobs.filter((j) => FINISHED.includes(j.status)).length / jobs.length;
}
