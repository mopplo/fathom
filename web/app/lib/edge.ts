export function liveEdge(p: number | null | undefined, mid: number | null | undefined): number | null {
  if (p == null || mid == null || Number.isNaN(p) || Number.isNaN(mid)) return null;
  return p - mid;
}

export function fmtNum(n: number | null | undefined, digits = 3): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(digits);
}

export function fmtSigned(n: number | null | undefined, digits = 3): string {
  if (n == null || Number.isNaN(n)) return "—";
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toFixed(digits)}`;
}
