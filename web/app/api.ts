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

export type ExecResponse = {
  generated_at: string;
  controls: Array<Record<string, unknown>>;
  positions: Array<Record<string, unknown>>;
  orders: Array<Record<string, unknown>>;
  today_pnl_by_strategy: Record<string, number>;
  by_lane: Record<string, ExecLaneStatus[]>;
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
  journal: () => getJson<{ decisions: unknown[]; trades: unknown[] }>("/api/journal"),
  calibration: () =>
    getJson<{
      n: number;
      mean_brier_ai: number | null;
      mean_brier_market: number | null;
      ai_beats_market: boolean | null;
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
