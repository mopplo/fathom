import type { ReliabilityBucket } from "../../api";

const SIZE = 240;
const PAD_L = 30;
const PAD_B = 26;
const PAD_T = 8;
const PAD_R = 8;
const PLOT_W = SIZE - PAD_L - PAD_R;
const PLOT_H = SIZE - PAD_T - PAD_B;

const x = (v: number) => PAD_L + v * PLOT_W;
const y = (v: number) => PAD_T + (1 - v) * PLOT_H;

function Series({
  buckets,
  color,
  maxN,
  label,
}: {
  buckets: ReliabilityBucket[];
  color: string;
  maxN: number;
  label: string;
}) {
  const pts = buckets.filter((b) => b.n > 0 && b.mean_p != null && b.hit_rate != null);
  return (
    <g aria-label={label}>
      <polyline
        fill="none"
        stroke={color}
        stroke-width="1.25"
        points={pts.map((b) => `${x(b.mean_p ?? 0)},${y(b.hit_rate ?? 0)}`).join(" ")}
      />
      {pts.map((b) => (
        <circle
          key={b.lo}
          cx={x(b.mean_p ?? 0)}
          cy={y(b.hit_rate ?? 0)}
          r={2 + 4 * Math.sqrt(b.n / maxN)}
          fill={color}
          fill-opacity="0.85"
        >
          <title>
            {`${label} ${(b.lo * 100).toFixed(0)}–${(b.hi * 100).toFixed(0)}%: predicted ${((b.mean_p ?? 0) * 100).toFixed(0)}%, happened ${((b.hit_rate ?? 0) * 100).toFixed(0)}% (n=${b.n})`}
          </title>
        </circle>
      ))}
    </g>
  );
}

/** Predicted probability vs how often it happened; the diagonal is perfect calibration. */
export function ReliabilityChart({
  ai,
  market,
}: {
  ai: ReliabilityBucket[];
  market: ReliabilityBucket[];
}) {
  const maxN = Math.max(1, ...ai.map((b) => b.n), ...market.map((b) => b.n));
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <figure class="chart">
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} class="chart-svg square" role="img" aria-label="calibration curve">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(0)} x2={x(1)} y1={y(t)} y2={y(t)} stroke="var(--line)" />
            <line x1={x(t)} x2={x(t)} y1={y(0)} y2={y(1)} stroke="var(--line)" />
            <text x={PAD_L - 5} y={y(t) + 3} text-anchor="end" class="chart-tick">
              {Math.round(t * 100)}
            </text>
            <text x={x(t)} y={SIZE - PAD_B + 12} text-anchor="middle" class="chart-tick">
              {Math.round(t * 100)}
            </text>
          </g>
        ))}
        <line
          x1={x(0)}
          y1={y(0)}
          x2={x(1)}
          y2={y(1)}
          stroke="var(--line-strong)"
          stroke-dasharray="3 3"
        />
        <Series buckets={market} color="var(--muted)" maxN={maxN} label="market" />
        <Series buckets={ai} color="var(--accent)" maxN={maxN} label="AI" />
        <text x={x(0.5)} y={SIZE - 2} text-anchor="middle" class="chart-axis">
          predicted %
        </text>
        <text
          x={9}
          y={y(0.5)}
          text-anchor="middle"
          class="chart-axis"
          transform={`rotate(-90 9 ${y(0.5)})`}
        >
          happened %
        </text>
      </svg>
      <figcaption class="chart-legend">
        <span>
          <i style={{ background: "var(--accent)" }} /> AI
        </span>
        <span>
          <i style={{ background: "var(--muted)" }} /> market price
        </span>
        <span class="muted">dot size = markets · on the dashed line = honest</span>
      </figcaption>
    </figure>
  );
}
