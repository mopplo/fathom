function coords(values: number[], width: number, height: number) {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  return values.map((value, index) => {
    const x = values.length === 1 ? width / 2 : (index / (values.length - 1)) * (width - 4) + 2;
    const y = height - 3 - ((value - min) / span) * (height - 8);
    return [x, y] as const;
  });
}

export function EquityCurve({
  series,
  width = 280,
  height = 72,
  shadeDrawdown = false,
}: {
  series: { t: string; equity: number }[];
  width?: number;
  height?: number;
  shadeDrawdown?: boolean;
}) {
  const values = series.map((point) => point.equity);
  if (!values.length) {
    return <div class="placeholder">No marks yet — the curve appears after equity snapshots</div>;
  }
  const last = values[values.length - 1] ?? 0;
  const stroke = last >= (values[0] ?? 0) ? "var(--ok)" : "var(--bad)";
  let peak = values[0] ?? 0;
  const peaks = values.map((value) => {
    peak = Math.max(peak, value);
    return peak;
  });
  const line = coords(values, width, height);
  const peakLine = coords(peaks, width, height);
  const area = [...peakLine, ...[...line].reverse()].map(([x, y]) => `${x},${y}`).join(" ");
  return (
    <div>
      <div class="meta" style={{ marginBottom: "0.25rem" }}>
        equity <strong class={stroke === "var(--ok)" ? "ok" : "bad"}>{last.toFixed(2)}</strong>
        {" · "}
        {values.length} marks
      </div>
      <svg width={width} height={height} class="sparkline" aria-label="equity curve">
        {shadeDrawdown ? <polygon points={area} fill="rgba(239, 106, 76, 0.18)" /> : null}
        <polyline
          fill="none"
          stroke={stroke}
          stroke-width="1.5"
          points={line.map(([x, y]) => `${x},${y}`).join(" ")}
        />
      </svg>
    </div>
  );
}
