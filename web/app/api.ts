export type BoardItem = {
  lane: "PRED" | "CRYPTO" | "CHAIN";
  tag: string | null;
  candidate_id: number;
  venue: string;
  market_id: string;
  question: string;
  yes_price: number;
  liquidity: number | null;
  volume_24h: number | null;
  spread: number | null;
  hours_to_end: number | null;
  end_time: string | null;
  token_ids: string[];
  yes_token_id: string | null;
  forecast: {
    id: number;
    p: number;
    m: number;
    edge: number | null;
    rationale: string;
    counterargument: string;
    confidence: number;
    prompt_version?: string | null;
    model?: string | null;
    created_at: string;
  } | null;
  decision: {
    id: number;
    action: string;
    suggested_size_usd: number;
    risk_allow: boolean;
    risk_reason: string;
  } | null;
  created_at: string;
  m: number | null;
  p: number | null;
  edge: number | null;
};

export type BoardResponse = { lane: string; generated_at: string; items: BoardItem[] };

export type CryptoResponse = {
  lane: string;
  symbols: string[];
  streams: string[];
  equity_usd: number;
  positions: Array<Record<string, unknown>>;
  fills: Array<Record<string, unknown>>;
  generated_at: string;
};

export type StatusResponse = {
  generated_at: string;
  candidates: number;
  forecasts: number;
  llm_today: { usage_date: string; cost_usd: number; calls: number };
  last_scan: Record<string, unknown> | null;
  jobs: Array<Record<string, unknown>>;
  error: string | null;
};

export type ExecLaneStatus = {
  strategy: string;
  mode: string;
  halted: boolean;
  today_pnl: number;
  loss_limit: number;
};

export type StrategyRow = {
  strategy: string;
  lane: string;
  mode: string;
  halted: boolean;
  bankroll_usd: number;
  version: string | null;
  trades: number | null;
  max_drawdown: number | null;
  pnl: number | null;
  benchmark_pnl?: number | null;
  excess_pnl?: number | null;
  min_samples: number;
  max_drawdown_pct: number;
};

export type StrategiesResponse = { strategies: StrategyRow[]; error?: string };
export type EquityPoint = {
  ts: string;
  strategy: string;
  mode: string;
  cash: number;
  mtm_value: number;
  realized: number;
  unrealized: number;
};
export type EquityResponse = { points: EquityPoint[]; error?: string };
export type OrdersResponse = {
  orders: Array<Record<string, unknown>>;
  total?: number | null;
  limit?: number;
  offset?: number;
  has_more?: boolean;
  error?: string;
};
export type BacktestRun = {
  id: number;
  strategy: string;
  strategy_version: string;
  report: Record<string, unknown> | null;
  created_at: string;
  params?: {
    symbols?: string[];
    interval?: string;
    sleeve_usd?: number;
    bankroll_usd?: number;
    segment?: string;
    [key: string]: unknown;
  } | null;
  started_at?: string | null;
  finished_at?: string | null;
};
export type BacktestsResponse = { runs: BacktestRun[]; error?: string };

export type ExecResponse = {
  generated_at: string;
  controls: Array<Record<string, unknown>>;
  positions: Array<Record<string, unknown>>;
  orders: Array<Record<string, unknown>>;
  today_pnl_by_strategy: Record<string, number>;
  by_lane: Record<string, ExecLaneStatus[]>;
  equity_series?: Record<string, { t: string; equity: number }[]>;
};

export type Heartbeat = {
  status: string | null;
  at: string | null;
  age_min: number | null;
  health: "ok" | "warn" | "bad" | "off";
  detail: Record<string, unknown> | null;
  error: string | null;
};

export type DeskAlert = {
  id: string;
  level: "bad" | "warn" | "info";
  lane: string;
  title: string;
  detail: string;
};

export type StrategyPortfolioRow = {
  strategy: string;
  lane: string;
  mode: string;
  halted: boolean;
  halt_reason: string;
  bankroll_usd: number;
  equity_usd: number;
  realized_usd: number;
  unrealized_usd: number;
  today_pnl_usd: number;
  loss_limit: number;
  invested_usd?: number | null;
};

export type OpenPositionRow = {
  strategy: string;
  lane: string;
  mode: string;
  symbol_or_market: string;
  title: string;
  side: string;
  qty: number;
  avg_price: number;
  mark_price: number;
  notional_usd: number;
  unrealized_usd: number;
  age_hours: number | null;
  mark_at?: string | null;
  mark_stale?: boolean;
  dust?: boolean;
};

export type TrendStatus = {
  epoch_started_at: string | null;
  equity: { t: string; equity: number }[];
  drawdown: { t: string; equity: number }[];
  btc_hold: { t: string; equity: number }[];
  last_result: string;
  no_trade_reason: string;
  next_run_at: string | null;
  halt_room: number;
  daily_loss_room: number;
};

export type PromotionRow = {
  strategy: string;
  lane: string;
  mode: string;
  halted: boolean;
  samples: number;
  min_samples: number;
  max_drawdown_pct: number | null;
  limit_drawdown_pct: number;
  edge_ok: boolean;
  stage: "LIVE" | "READY" | "PAPER" | "RESEARCH";
  last_activity_at: string | null;
  paper_evaluation?: {
    ready: boolean;
    collecting: boolean;
    days: number;
    closed: number;
    return_pct: number | null;
    benchmark_pct: number | null;
    reason: string;
    median_deviation?: number | null;
    checks?: Array<{ id: string; ok: boolean; label: string; value: string }>;
    evaluated_at?: string | null;
  } | null;
};

export type OverviewResponse = {
  generated_at: string;
  heartbeats: {
    scan: Heartbeat;
    exec: Heartbeat;
    settle: Heartbeat;
    chain: Heartbeat;
  };
  funnel: {
    candidates_today: number;
    forecasts_today: number;
    orders_today: number;
    fills_today: number;
    chain_signals_today: number;
    candidates_total: number;
    forecasts_total: number;
  };
  empty_reasons: Record<string, string>;
  calibration: {
    n: number;
    mean_brier_ai: number | null;
    mean_brier_market: number | null;
    ai_beats_market: boolean | null;
  };
  portfolio?: {
    total: {
      bankroll_usd: number;
      equity_usd: number;
      realized_usd: number;
      unrealized_usd: number;
      today_pnl_usd: number;
      invested_usd?: number | null;
    };
    strategies: StrategyPortfolioRow[];
    equity_series: Record<string, { t: string; equity: number }[]>;
  };
  ai_edge?: {
    pred: {
      n: number;
      brier_ai: number | null;
      brier_market: number | null;
      skill: number | null;
      skill_ci_low?: number | null;
      skill_ci_high?: number | null;
      shrinkage_w: number;
      status:
        | "cold_start"
        | "blocked_negative_skill"
        | "blocked_uncertain"
        | "blocked_unprofitable"
        | "calibrated";
      arms?: Array<{
        prompt_version: string;
        model: string;
        models?: string[];
        active: boolean;
        n: number;
        brier_ai: number | null;
        brier_market: number | null;
        skill: number | null;
        skill_ci_low: number | null;
        skill_ci_high: number | null;
        shrinkage_w: number;
        status: string;
      }>;
      by_category: Record<
        string,
        {
          n: number;
          brier_ai: number | null;
          brier_market: number | null;
          skill: number | null;
          shrinkage_w: number;
          status: string;
        }
      >;
      top_positive: Array<{
        market_id: string;
        question: string;
        side: "YES" | "NO";
        p_raw: number;
        p_cal: number;
        m: number;
        net_edge: number;
      }>;
    };
    crypto: Array<{
      strategy: string;
      version: string | null;
      trades: number | null;
      pnl: number | null;
      benchmark_pnl: number | null;
      excess_pnl: number | null;
      max_drawdown: number | null;
      created_at: string | null;
    }>;
    chain: Array<{
      kind: string;
      total: number;
      n_1h: number;
      mean_ret_1h: number | null;
      median_ret_1h?: number | null;
      win_rate_1h: number | null;
      n_4h: number;
      mean_ret_4h: number | null;
      median_ret_4h?: number | null;
      win_rate_4h: number | null;
      n_24h: number;
      mean_ret_24h: number | null;
      median_ret_24h?: number | null;
      win_rate_24h: number | null;
      cells?: Record<"1h" | "4h" | "24h", ChainCell>;
    }>;
  };
  alerts?: DeskAlert[];
  open_positions?: OpenPositionRow[];
  promotion?: PromotionRow[];
  recent_orders: Array<Record<string, unknown>>;
  trend?: TrendStatus | null;
};

export type ChainCell = {
  n: number;
  missing: number;
  missing_rate: number;
  mean: number | null;
  median: number | null;
  net_median: number | null;
  net_median_ci: [number, number] | null;
  net_win_rate: number | null;
  net_win_ci: [number, number] | null;
  conservative_net_median: number | null;
  net_mean?: number | null;
  conservative_net_mean?: number | null;
  p_value: number | null;
  significant: boolean;
};

export type ChainPair = Record<string, unknown> & {
  chain_id: string;
  pair_address: string;
  base_symbol?: string;
  quote_symbol?: string;
};

export type ChainResponse = {
  lane: string;
  pairs: ChainPair[];
  signals: Array<Record<string, unknown>>;
  generated_at: string;
  error?: string;
};

export type ReliabilityBucket = {
  lo: number;
  hi: number;
  n: number;
  mean_p: number | null;
  hit_rate: number | null;
};

export type SkillPoint = {
  week: string;
  n: number;
  skill: number;
  ci_low: number | null;
  ci_high: number | null;
};

export type ShadowReturns = {
  n: number;
  wins: number;
  stake_usd: number;
  pnl_usd: number;
  total_return: number | null;
  mean_return: number | null;
  ci_low: number | null;
  ci_high: number | null;
  min_edge: number;
};

export type EvidenceResponse = {
  n: number;
  shadow?: ShadowReturns;
  shadow_arms?: Array<ShadowReturns & { prompt_version: string; model: string; active: boolean }>;
  prompt_version: string | null;
  model: string | null;
  reliability: { ai: ReliabilityBucket[]; market: ReliabilityBucket[] };
  skill_series: SkillPoint[];
  divergence: {
    threshold: number;
    n: number;
    brier_ai: number | null;
    brier_market: number | null;
    skill: number | null;
    ci_low: number | null;
    ci_high: number | null;
  };
  error?: string;
};

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json() as Promise<T>;
}

export const api = {
  board: () => getJson<BoardResponse>("/api/board"),
  crypto: () => getJson<CryptoResponse>("/api/crypto"),
  status: () => getJson<StatusResponse>("/api/status"),
  exec: () => getJson<ExecResponse>("/api/exec"),
  strategies: () => getJson<StrategiesResponse>("/api/strategies"),
  equity: (strategy: string) =>
    getJson<EquityResponse>(`/api/equity?strategy=${encodeURIComponent(strategy)}`),
  orders: (opts: { limit?: number; offset?: number; status?: string } = {}) => {
    const params = new URLSearchParams({
      limit: String(opts.limit ?? 50),
      offset: String(opts.offset ?? 0),
      status: opts.status ?? "all",
    });
    return getJson<OrdersResponse>(`/api/orders?${params}`);
  },
  forecastDetail: (id: number) =>
    getJson<{ id: number; rationale: string; counterargument: string; error?: string }>(
      `/api/forecasts/${id}`,
    ),
  orderDetail: (id: string) =>
    getJson<{ id: number; quote_snapshot: unknown; error?: string }>(
      `/api/orders/${encodeURIComponent(id)}`,
    ),
  backtests: () => getJson<BacktestsResponse>("/api/backtests"),
  overview: () => getJson<OverviewResponse>("/api/overview"),
  chain: () => getJson<ChainResponse>("/api/chain"),
  evidence: () => getJson<EvidenceResponse>("/api/evidence"),
  journal: () => getJson<{ decisions: unknown[]; trades: unknown[] }>("/api/journal"),
  calibration: () =>
    getJson<{
      n: number;
      mean_brier_ai: number | null;
      mean_brier_market: number | null;
      ai_beats_market: boolean | null;
      deduped?: {
        n: number;
        mean_brier_ai: number | null;
        mean_brier_market: number | null;
        ai_beats_market: boolean | null;
      };
      rows: unknown[];
    }>("/api/calibration"),
  llm: () => getJson<{ rows: unknown[] }>("/api/llm"),
  async decision(id: number, action: "take" | "skip", token: string) {
    const res = await fetch(`/api/decisions/${id}`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-fathom-token": token,
      },
      body: JSON.stringify({ action }),
    });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  },
  async controls(
    payload: { action: string; strategy?: string; mode?: string },
    token: string,
  ) {
    const res = await fetch("/api/controls", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-fathom-token": token,
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  },
  async fill(payload: Record<string, unknown>, token: string) {
    const res = await fetch("/fills", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-fathom-token": token,
      },
      body: JSON.stringify({ ...payload, token }),
    });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  },
};

/** Browser-side public market data (no Worker proxy). */
export async function fetchPolyBook(tokenId: string): Promise<{ bids: [number, number][]; asks: [number, number][] }> {
  const res = await fetch(`https://clob.polymarket.com/book?token_id=${encodeURIComponent(tokenId)}`);
  if (!res.ok) throw new Error(`poly book ${res.status}`);
  const data = (await res.json()) as {
    bids?: { price: string; size: string }[];
    asks?: { price: string; size: string }[];
  };
  const bids = (data.bids ?? [])
    .map((l) => [Number(l.price), Number(l.size)] as [number, number])
    .filter((x) => Number.isFinite(x[0]) && Number.isFinite(x[1]))
    .slice(0, 10);
  const asks = (data.asks ?? [])
    .map((l) => [Number(l.price), Number(l.size)] as [number, number])
    .filter((x) => Number.isFinite(x[0]) && Number.isFinite(x[1]))
    .slice(0, 10);
  return { bids, asks };
}

export async function fetchPolyHistory(tokenId: string, fidelity = 60): Promise<number[]> {
  const end = Math.floor(Date.now() / 1000);
  const start = end - 24 * 3600;
  const url = `https://clob.polymarket.com/prices-history?market=${encodeURIComponent(tokenId)}&startTs=${start}&endTs=${end}&fidelity=${fidelity}`;
  const res = await fetch(url);
  if (!res.ok) return [];
  const data = (await res.json()) as { history?: { t: number; p: number }[] };
  return (data.history ?? []).map((h) => Number(h.p)).filter((n) => Number.isFinite(n));
}

export async function fetchBinanceDepth(symbol: string): Promise<{ bids: [number, number][]; asks: [number, number][] }> {
  const res = await fetch(
    `https://data-api.binance.vision/api/v3/depth?symbol=${encodeURIComponent(symbol)}&limit=10`,
  );
  if (!res.ok) throw new Error(`binance depth ${res.status}`);
  const data = (await res.json()) as { bids: string[][]; asks: string[][] };
  return {
    bids: (data.bids ?? []).map((r) => [Number(r[0]), Number(r[1])] as [number, number]),
    asks: (data.asks ?? []).map((r) => [Number(r[0]), Number(r[1])] as [number, number]),
  };
}

export async function fetchBinanceCloses(symbol: string, interval = "1h", limit = 60): Promise<number[]> {
  const res = await fetch(
    `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(symbol)}&interval=${interval}&limit=${limit}`,
  );
  if (!res.ok) return [];
  const data = (await res.json()) as unknown[][];
  return data.map((row) => Number(row[4])).filter((n) => Number.isFinite(n));
}
