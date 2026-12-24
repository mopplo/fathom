import type { SkillPoint } from "../../api";

const W = 420;
const H = 200;
const PAD_L = 36;
const PAD_R = 8;
const PAD_T = 10;
const PAD_B = 24;

/** Cumulative AI skill vs the market with its 95% interval; above zero means AI is better. */
export function SkillChart({ points }: { points: SkillPoint[] }) {
  const lows = points.map((p) => p.ci_low ?? p.skill);
  const highs = points.map((p) => p.ci_high ?? p.skill);
  const lo = Math.min(-0.05, ...lows);
  const hi = Math.max(0.05, ...highs);
  const span = hi - lo || 1;
  const x = (i: number) =>
    points.length === 1 ? PAD_L + (W - PAD_L - PAD_R) / 2 : PAD_L + (i / (points.length - 1)) * (W - PAD_L - PAD_R);
  const y = (v: number) => PAD_T + ((hi - v) / span) * (H - PAD_T - PAD_B);
  const band = [
    ...points.map((p, i) => `${x(i)},${y(p.ci_high ?? p.skill)}`),
    ...[...points].reverse().map((p, j) => `${x(points.length - 1 - j)},${y(p.ci_low ?? p.skill)}`),
  ].join(" ");
  const last = points[points.length - 1];
  const tickVals = [lo, 0, hi];

  return (
    <figure class="chart">
      <svg viewBox={`0 0 ${W} ${H}`} class="chart-svg" role="img" aria-label="AI skill over time">
        {tickVals.map((t) => (
          <g key={t}>
            <line
              x1={PAD_L}
              x2={W - PAD_R}
              y1={y(t)}
              y2={y(t)}
              stroke={t === 0 ? "var(--line-strong)" : "var(--line)"}
              stroke-dasharray={t === 0 ? "3 3" : undefined}
            />
            <text x={PAD_L - 5} y={y(t) + 3} text-anchor="end" class="chart-tick">
              {`${t > 0 ? "+" : ""}${(t * 100).toFixed(0)}%`}
            </text>
          </g>
        ))}
        <polygon points={band} fill="var(--accent)" fill-opacity="0.12" />
        <polyline
          fill="none"
          stroke="var(--accent)"
          stroke-width="1.5"
          points={points.map((p, i) => `${x(i)},${y(p.skill)}`).join(" ")}
        />
        {points.map((p, i) => (
          <circle key={p.week} cx={x(i)} cy={y(p.skill)} r="2.2" fill="var(--accent)">
            <title>
              {`week of ${p.week}: ${(p.skill * 100).toFixed(1)}% (n=${p.n}` +
                (p.ci_low != null && p.ci_high != null
                  ? `, 95% ${(p.ci_low * 100).toFixed(1)}% to ${(p.ci_high * 100).toFixed(1)}%)`
                  : ")")}
            </title>
          </circle>
        ))}
        <text x={PAD_L} y={H - 4} class="chart-tick">
          {points[0]?.week}
        </text>
        <text x={W - PAD_R} y={H - 4} text-anchor="end" class="chart-tick">
          {last?.week}
        </text>
      </svg>
      <figcaption class="chart-legend">
        <span>
          <i style={{ background: "var(--accent)" }} /> skill, cumulative
        </span>
        <span class="muted">shaded = 95% range · above the dashed line = AI beats the market</span>
      </figcaption>
    </figure>
  );
}
