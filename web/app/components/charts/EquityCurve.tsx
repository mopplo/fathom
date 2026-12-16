import { sparkPoints } from "../../lib/sparkline";

export function EquityCurve({
  series,
  width = 280,
  height = 64,
}: {
  series: { t: string; equity: number }[];
  width?: number;
  height?: number;
}) {
  const values = series.map((s) => s.equity);
  if (!values.length) {
    return <div class="placeholder">No fills yet — equity curve appears after paper trades</div>;
  }
  const last = values[values.length - 1] ?? 0;
  const stroke = last >= 0 ? "var(--ok)" : "var(--bad)";
  return (
    <div>
      <div class="meta" style={{ marginBottom: "0.25rem" }}>
        equity <strong class={last >= 0 ? "ok" : "bad"}>{last.toFixed(2)}</strong> · {values.length}{" "}
        fills
      </div>
      <svg width={width} height={height} class="sparkline" aria-label="equity curve">
        <polyline fill="none" stroke={stroke} stroke-width="1.5" points={sparkPoints(values, width, height)} />
      </svg>
    </div>
  );
}
