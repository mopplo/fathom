function coords(values: number[], width: number, height: number, min: number, span: number) {
  return values.map((value, index) => {
    const x = values.length === 1 ? width / 2 : (index / (values.length - 1)) * (width - 4) + 2;
    const y = height - 3 - ((value - min) / span) * (height - 8);
    return [x, y] as const;
  });
}

function points(line: ReadonlyArray<readonly [number, number]>): string {
  return line.map(([x, y]) => `${x},${y}`).join(" ");
}

export function EquityCurve({
  series,
  compare,
  width = 480,
  height = 84,
  shadeDrawdown = false,
  unit = "usd",
  empty = "Awaiting mark-to-market snapshots — Fly writes marks after each tick",
}: {
  series: { t: string; equity: number }[];
  compare?: { t: string; equity: number }[];
  width?: number;
  height?: number;
  shadeDrawdown?: boolean;
  unit?: "usd" | "pct";
  empty?: string;
}) {
  const values = series.map((point) => point.equity);
  if (!values.length) {
    return <div class="empty-inline">{empty}</div>;
  }
  const compareValues = (compare ?? []).map((point) => point.equity);
  const first = values[0] ?? 0;
  const last = values[values.length - 1] ?? 0;
  const delta = last - first;
  const stroke = delta >= 0 ? "var(--ok)" : "var(--bad)";
  let peak = first;
  const peaks = values.map((value) => {
    peak = Math.max(peak, value);
    return peak;
  });
  const all = [...values, ...compareValues, ...(shadeDrawdown ? peaks : [])];
  const min = Math.min(...all);
  const max = Math.max(...all);
  const span = max - min || 1;
  const line = coords(values, width, height, min, span);
  const peakLine = coords(peaks, width, height, min, span);
  const compareLine = compareValues.length ? coords(compareValues, width, height, min, span) : [];
  const area = [...peakLine, ...[...line].reverse()].map(([x, y]) => `${x},${y}`).join(" ");
  const lastLabel = unit === "pct" ? `${(last * 100).toFixed(2)}%` : `$${last.toFixed(2)}`;
  const deltaLabel =
    unit === "pct"
      ? `${delta >= 0 ? "+" : ""}${(delta * 100).toFixed(2)}%`
      : `${delta >= 0 ? "+" : ""}${delta.toFixed(2)}`;
  return (
    <div class="eq-curve-wrap">
      <div class="meta" style={{ marginBottom: "0.3rem" }}>
        mark <strong>{lastLabel}</strong>
        {" · "}
        window <span class={delta >= 0 ? "ok" : "bad"}>{deltaLabel}</span>
        {" · "}
        {values.length} pts
        {compareValues.length ? " · BTC hold" : ""}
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
        {compareLine.length ? (
          <polyline
            fill="none"
            stroke="var(--muted)"
            stroke-width="1.2"
            vector-effect="non-scaling-stroke"
            points={points(compareLine)}
          />
        ) : null}
        <polyline
          fill="none"
          stroke={stroke}
          stroke-width="1.5"
          vector-effect="non-scaling-stroke"
          points={points(line)}
        />
      </svg>
    </div>
  );
}
