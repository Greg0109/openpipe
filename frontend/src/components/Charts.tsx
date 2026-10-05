import { useId, useState } from "react";

const W = 640;
const PAD = { l: 44, r: 10, t: 12, b: 24 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const mag = 10 ** Math.floor(Math.log10(v));
  const n = v / mag;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag;
}

export interface Series {
  id: string;
  label: string;
  /** CSS colour, e.g. `var(--accent)`. */
  color: string;
  points: { x: number; y: number }[];
}

/** Hand-made line chart (area under the first series), with a hover read-out. */
export function LineChart({
  series,
  height = 170,
  xFormat,
  yFormat,
  label,
}: {
  series: Series[];
  height?: number;
  xFormat: (x: number) => string;
  yFormat: (y: number) => string;
  label: string;
}) {
  const gid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const all = series.flatMap((s) => s.points);
  if (all.length === 0) return <div className="chart-empty muted">No samples yet</div>;
  const xMax = Math.max(1, ...all.map((p) => p.x));
  const yMax = niceMax(Math.max(...all.map((p) => p.y)) * 1.1);
  const iw = W - PAD.l - PAD.r;
  const ih = height - PAD.t - PAD.b;
  const sx = (x: number) => PAD.l + (x / xMax) * iw;
  const sy = (y: number) => PAD.t + ih - (y / yMax) * ih;
  const ticks = [0, yMax / 2, yMax];
  const base = series[0].points;
  const hoverPoint = hover !== null ? base[hover] : null;

  const onMove = (e: React.MouseEvent<SVGRectElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * xMax;
    let best = 0;
    base.forEach((p, i) => {
      if (Math.abs(p.x - x) < Math.abs(base[best].x - x)) best = i;
    });
    setHover(best);
  };

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={label}>
        <defs>
          <linearGradient id={gid} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor={series[0].color} stopOpacity="0.28" />
            <stop offset="100%" stopColor={series[0].color} stopOpacity="0" />
          </linearGradient>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={sy(t)} y2={sy(t)} className="chart-grid" />
            <text x={PAD.l - 6} y={sy(t) + 3} textAnchor="end" className="chart-tick">
              {yFormat(t)}
            </text>
          </g>
        ))}
        {[0, 0.5, 1].map((f) => (
          <text
            key={f}
            x={sx(xMax * f)}
            y={height - 6}
            textAnchor={f === 0 ? "start" : f === 1 ? "end" : "middle"}
            className="chart-tick"
          >
            {xFormat(xMax * f)}
          </text>
        ))}
        {base.length > 1 && (
          <path
            d={`M${sx(base[0].x)},${sy(0)} ${base.map((p) => `L${sx(p.x)},${sy(p.y)}`).join(" ")} L${sx(base[base.length - 1].x)},${sy(0)} Z`}
            fill={`url(#${gid})`}
          />
        )}
        {series.map((s) => (
          <polyline
            key={s.id}
            points={s.points.map((p) => `${sx(p.x)},${sy(p.y)}`).join(" ")}
            fill="none"
            stroke={s.color}
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}
        {series.map((s) =>
          s.points.length === 1 ? (
            <circle key={s.id} cx={sx(s.points[0].x)} cy={sy(s.points[0].y)} r={3} fill={s.color} />
          ) : null,
        )}
        {hoverPoint && (
          <line
            x1={sx(hoverPoint.x)}
            x2={sx(hoverPoint.x)}
            y1={PAD.t}
            y2={PAD.t + ih}
            className="chart-cursor"
          />
        )}
        {/* biome-ignore lint/a11y/noStaticElementInteractions: pointer read-out only; the data is in the table/labels */}
        <rect
          x={PAD.l}
          y={PAD.t}
          width={iw}
          height={ih}
          fill="transparent"
          onMouseMove={onMove}
          onMouseLeave={() => setHover(null)}
        />
      </svg>
      <div className="chart-legend">
        {series.map((s) => {
          const at = hover !== null ? s.points[hover] : s.points[s.points.length - 1];
          return (
            <span key={s.id} className="legend-item">
              <i style={{ background: s.color }} />
              {s.label}
              {at && <b className="mono">{yFormat(at.y)}</b>}
            </span>
          );
        })}
        {hoverPoint && <span className="muted mono">@ {xFormat(hoverPoint.x)}</span>}
      </div>
    </div>
  );
}

export interface Bar {
  id: string;
  label: string;
  value: number;
  /** Status tone class suffix (`success`, `failed`, ...). */
  tone: string;
  title: string;
}

/** Hand-made bar chart; every bar carries a native tooltip (`title`). */
export function BarChart({
  bars,
  height = 170,
  yFormat,
  label,
}: {
  bars: Bar[];
  height?: number;
  yFormat: (y: number) => string;
  label: string;
}) {
  if (bars.length === 0) return <div className="chart-empty muted">No data yet</div>;
  const yMax = niceMax(Math.max(...bars.map((b) => b.value)) * 1.1);
  const iw = W - PAD.l - PAD.r;
  const ih = height - PAD.t - PAD.b;
  const slot = iw / bars.length;
  const bw = Math.min(26, slot * 0.66);
  const sy = (y: number) => PAD.t + ih - (y / yMax) * ih;
  const every = Math.ceil(bars.length / 14);
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={label}>
        {[0, yMax / 2, yMax].map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={sy(t)} y2={sy(t)} className="chart-grid" />
            <text x={PAD.l - 6} y={sy(t) + 3} textAnchor="end" className="chart-tick">
              {yFormat(t)}
            </text>
          </g>
        ))}
        {bars.map((b, i) => {
          const x = PAD.l + i * slot + (slot - bw) / 2;
          const h = Math.max(b.value > 0 ? 2 : 0, (b.value / yMax) * ih);
          return (
            <g key={b.id} className={`st-${b.tone}`}>
              <rect x={x} y={sy(0) - h} width={bw} height={h} rx={3} className="bar-fill">
                <title>{b.title}</title>
              </rect>
              {i % every === 0 && (
                <text x={x + bw / 2} y={height - 6} textAnchor="middle" className="chart-tick">
                  {b.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
