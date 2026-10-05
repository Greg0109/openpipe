import { useState } from "react";
import type { Stats } from "../../api/types";

/** Hand-made stacked bar chart: success (bottom) + failed (top) per day. */
export function DailyChart({ data }: { data: Stats["by_day"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640;
  const H = 200;
  const pad = { l: 28, r: 8, t: 12, b: 24 };
  const max = Math.max(4, ...data.map((d) => d.success + d.failed));
  const niceMax = Math.ceil(max / 4) * 4;
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;
  const slot = iw / Math.max(1, data.length);
  const bw = Math.min(28, slot * 0.62);
  const y = (v: number) => pad.t + ih - (v / niceMax) * ih;
  const ticks = [0, niceMax / 2, niceMax];
  const total = data.reduce((a, d) => a + d.success + d.failed, 0);

  return (
    <div className="chart">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Runs per day for the last ${data.length} days: ${total} runs`}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} className="chart-grid" />
            <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" className="chart-tick">
              {t}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = pad.l + i * slot + (slot - bw) / 2;
          const sH = (d.success / niceMax) * ih;
          const fH = (d.failed / niceMax) * ih;
          const date = new Date(`${d.date}T12:00:00`);
          return (
            // biome-ignore lint/a11y/noStaticElementInteractions: decorative hover target; values are in the aria-label
            <g
              key={d.date}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              className={hover === i ? "bar hover" : "bar"}
            >
              <rect x={pad.l + i * slot} y={pad.t} width={slot} height={ih} fill="transparent" />
              <rect
                x={x}
                y={y(d.success)}
                width={bw}
                height={Math.max(0, sH)}
                rx={3}
                className="bar-success"
                style={{ animationDelay: `${i * 18}ms` }}
              />
              {d.failed > 0 && (
                <rect
                  x={x}
                  y={y(d.success) - fH}
                  width={bw}
                  height={fH}
                  rx={3}
                  className="bar-failed"
                  style={{ animationDelay: `${i * 18}ms` }}
                />
              )}
              {(i % 2 === 1 || data.length < 8) && (
                <text x={x + bw / 2} y={H - 6} textAnchor="middle" className="chart-tick">
                  {date.getDate()}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {hover !== null && data[hover] && (
        <div
          className="chart-tip"
          style={{ left: `${((pad.l + hover * slot + slot / 2) / W) * 100}%` }}
        >
          <b>
            {new Date(`${data[hover].date}T12:00:00`).toLocaleDateString("en-GB", {
              day: "numeric",
              month: "short",
            })}
          </b>
          <span className="tip-s">{data[hover].success} passed</span>
          <span className="tip-f">{data[hover].failed} failed</span>
        </div>
      )}
      <div className="chart-legend">
        <span>
          <i className="lg lg-s" /> Success
        </span>
        <span>
          <i className="lg lg-f" /> Failed
        </span>
      </div>
    </div>
  );
}
