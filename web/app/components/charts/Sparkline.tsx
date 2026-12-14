import { sparkPoints } from "../../lib/sparkline";

export function Sparkline({
  values,
  width = 160,
  height = 36,
  stroke = "var(--accent)",
}: {
  values: number[];
  width?: number;
  height?: number;
  stroke?: string;
}) {
  if (!values.length) {
    return <div class="muted" style={{ fontSize: "0.7rem" }}>no history</div>;
  }
  const pts = sparkPoints(values, width, height);
  return (
    <svg width={width} height={height} class="sparkline" aria-hidden="true">
      <polyline fill="none" stroke={stroke} stroke-width="1.4" points={pts} />
    </svg>
  );
}
