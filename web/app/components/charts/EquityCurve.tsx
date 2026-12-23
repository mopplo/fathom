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
  width = 480,
  height = 84,
  shadeDrawdown = false,
}: {
  series: { t: string; equity: number }[];
  width?: number;
  height?: number;
  shadeDrawdown?: boolean;
}) {
  const values = series.map((point) => point.equity);
  if (!values.length) {
    return (
      <div class="empty-inline">
        Awaiting mark-to-market snapshots — Fly writes marks after each tick
      </div>
    );
  }
  const first = values[0] ?? 0;
  const last = values[values.length - 1] ?? 0;
  const delta = last - first;
  const stroke = delta >= 0 ? "var(--ok)" : "var(--bad)";
  let peak = first;
  const peaks = values.map((value) => {
    peak = Math.max(peak, value);
    return peak;
  });
  const line = coords(values, width, height);
  const peakLine = coords(peaks, width, height);
  const area = [...peakLine, ...[...line].reverse()].map(([x, y]) => `${x},${y}`).join(" ");
  return (
    <div class="eq-curve-wrap">
      <div class="meta" style={{ marginBottom: "0.3rem" }}>
        mark <strong>${last.toFixed(2)}</strong>
        {" · "}
        window{" "}
        <span class={delta >= 0 ? "ok" : "bad"}>
          {delta >= 0 ? "+" : ""}
          {delta.toFixed(2)}
        </span>
        {" · "}
        {values.length} pts
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        height={height}
        preserveAspectRatio="none"
        class="sparkline"
        aria-label="equity curve"
      >
        {shadeDrawdown ? <polygon points={area} fill="rgba(239, 106, 76, 0.16)" /> : null}
        <polyline
          fill="none"
          stroke={stroke}
          stroke-width="1.5"
          vector-effect="non-scaling-stroke"
          points={line.map(([x, y]) => `${x},${y}`).join(" ")}
        />
      </svg>
    </div>
  );
}
