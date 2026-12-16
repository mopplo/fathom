export type Lane = "PRED" | "CRYPTO" | "CHAIN";

export function parseClobTokenIds(raw: unknown): string[] {
  if (!raw || typeof raw !== "object") return [];
  const row = raw as Record<string, unknown>;
  let tokens = row.clobTokenIds;
  if (typeof tokens === "string") {
    try {
      tokens = JSON.parse(tokens);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(tokens)) return [];
  return tokens.map((t) => String(t)).filter(Boolean);
}

export function laneForVenue(venue: string | null | undefined): Lane {
  const v = (venue || "").toLowerCase();
  if (v === "polymarket") return "PRED";
  if (v === "cex" || v === "binance" || v.endsWith("usdt")) return "CRYPTO";
  return "CHAIN";
}

export function liveEdge(p: number | null | undefined, mid: number | null | undefined): number | null {
  if (p == null || mid == null || Number.isNaN(p) || Number.isNaN(mid)) return null;
  return p - mid;
}

export function hoursToEnd(endTime: string | null | undefined, now = Date.now()): number | null {
  if (!endTime) return null;
  const t = Date.parse(endTime);
  if (Number.isNaN(t)) return null;
  return (t - now) / 3600000;
}
