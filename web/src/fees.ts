type Row = Record<string, unknown>;

/** Highest standard taker rate, used for research when historical fee data is missing. */
export const CONSERVATIVE_POLYMARKET_RATE = 0.05;

export function polymarketFee(shares: number, price: number, rate: number): number {
  return shares * rate * price * (1 - price);
}

function obj(v: unknown): Row | null {
  if (Array.isArray(v)) return obj(v[0]);
  if (typeof v === "string") {
    try {
      return obj(JSON.parse(v));
    } catch {
      return null;
    }
  }
  return v && typeof v === "object" ? (v as Row) : null;
}

export function polymarketFeeRate(raw: unknown): number | null {
  const r = obj(raw);
  if (!r) return null;
  if (r.feesEnabled === false) return 0;
  const schedule = obj(r.feeSchedule);
  if (!schedule || schedule.rate == null) return null;
  const rate = Number(schedule.rate);
  const exponent = Number(schedule.exponent ?? 1);
  if (!Number.isFinite(rate) || rate < 0 || exponent !== 1) return null;
  return rate;
}

export function forecastFeeRate(fc: Row): number {
  const direct = fc.fee_rate;
  if (typeof direct === "number" && Number.isFinite(direct) && direct >= 0) return direct;
  const fromSnapshot = polymarketFeeRate(obj(fc.market_snapshots));
  if (fromSnapshot != null) return fromSnapshot;
  return CONSERVATIVE_POLYMARKET_RATE;
}

export function shadowEntry(m: number, spread: number | null | undefined, rate: number): number {
  const price = m + (spread != null ? spread / 2 : 0.015);
  return price + polymarketFee(1, price, rate);
}
