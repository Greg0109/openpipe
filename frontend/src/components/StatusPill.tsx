import {
  Ban,
  CheckCircle2,
  CircleDashed,
  Clock,
  Loader2,
  MinusCircle,
  XCircle,
} from "lucide-react";
import { type AnyStatus, labelOf, toneOf } from "../lib/status";

export function StatusIcon({ status, size = 14 }: { status: AnyStatus; size?: number }) {
  const tone = toneOf(status);
  const props = { size, "aria-hidden": true, strokeWidth: 2.25 } as const;
  switch (tone) {
    case "success":
      return <CheckCircle2 {...props} />;
    case "failed":
      return <XCircle {...props} />;
    case "running":
      return <Loader2 {...props} className="spin" />;
    case "queued":
      return status === "pending" ? <CircleDashed {...props} /> : <Clock {...props} />;
    case "cancelled":
      return <Ban {...props} />;
    default:
      return <MinusCircle {...props} />;
  }
}

export function StatusPill({ status, compact = false }: { status: AnyStatus; compact?: boolean }) {
  const tone = toneOf(status);
  return (
    <span
      className={`pill st-${tone}${compact ? " compact" : ""}`}
      data-status={status}
      data-tone={tone}
    >
      <StatusIcon status={status} size={compact ? 12 : 13} />
      <span>{labelOf(status)}</span>
    </span>
  );
}

export function StatusDot({ status }: { status: AnyStatus }) {
  const tone = toneOf(status);
  return <span className={`sdot st-${tone}`} role="img" aria-label={labelOf(status)} />;
}
