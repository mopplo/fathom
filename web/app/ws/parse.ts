export type PolyTick = {
  assetId: string;
  mid: number | null;
  bid: number | null;
  ask: number | null;
  last: number | null;
  eventType: string;
};

function asNum(v: unknown): number | null {
  if (v == null) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** Parse one Polymarket market-channel frame (object or array payload). */
export function parsePolymarketFrame(raw: unknown): PolyTick[] {
  const frames = Array.isArray(raw) ? raw : [raw];
  const out: PolyTick[] = [];
  for (const frame of frames) {
    if (!frame || typeof frame !== "object") continue;
    const f = frame as Record<string, unknown>;
    const eventType = String(f.event_type || f.type || "");
    const assetId = String(f.asset_id || f.assetId || "");
    if (!assetId) continue;

    if (eventType === "best_bid_ask") {
      const bid = asNum(f.best_bid ?? f.bid);
      const ask = asNum(f.best_ask ?? f.ask);
      const mid = bid != null && ask != null ? (bid + ask) / 2 : bid ?? ask;
      out.push({ assetId, mid, bid, ask, last: null, eventType });
      continue;
    }

    if (eventType === "last_trade_price" || eventType === "price_change") {
      const last = asNum(f.price ?? f.last_trade_price);
      const bid = asNum(f.best_bid);
      const ask = asNum(f.best_ask);
      const mid =
        bid != null && ask != null ? (bid + ask) / 2 : last ?? bid ?? ask;
      out.push({ assetId, mid, bid, ask, last, eventType });
      continue;
    }

    if (eventType === "book") {
      const bids = Array.isArray(f.bids) ? f.bids : [];
      const asks = Array.isArray(f.asks) ? f.asks : [];
      const bid = bids.length ? asNum((bids[0] as { price?: unknown }).price) : null;
      const ask = asks.length ? asNum((asks[0] as { price?: unknown }).price) : null;
      const mid = bid != null && ask != null ? (bid + ask) / 2 : bid ?? ask;
      out.push({ assetId, mid, bid, ask, last: null, eventType });
    }
  }
  return out;
}

export type BinanceTrade = {
  symbol: string;
  price: number;
};

export function parseBinanceTrade(raw: unknown): BinanceTrade | null {
  if (!raw || typeof raw !== "object") return null;
  const msg = raw as Record<string, unknown>;
  const data = (msg.data && typeof msg.data === "object" ? msg.data : msg) as Record<
    string,
    unknown
  >;
  const symbol = String(data.s || "").toUpperCase();
  const price = asNum(data.p);
  if (!symbol || price == null) return null;
  return { symbol, price };
}
