import { signal, computed } from "@preact/signals";
import type {
  BoardItem,
  ChainResponse,
  CryptoResponse,
  ExecResponse,
  OverviewResponse,
  StatusResponse,
} from "./api";
import { liveEdge } from "./lib/edge";

export type Tab = "TODAY" | "MARKETS" | "EVIDENCE" | "LEDGER";
export type MarketLane = "PRED" | "CRYPTO" | "CHAIN";
export type ConnState = "LIVE" | "RECONNECTING" | "STALE" | "OFF";
export type DrawerId = "journal" | "fill" | "keys" | "ops" | null;
export type TapeFilter = "ALL" | "EXEC";

export type LiveQuote = {
  mid: number | null;
  bid: number | null;
  ask: number | null;
  last: number | null;
  updatedAt: number;
  flashUntil: number;
};

export const tab = signal<Tab>("TODAY");
export const marketsSub = signal<MarketLane>("PRED");

export function openMarket(sub: MarketLane) {
  marketsSub.value = sub;
  tab.value = "MARKETS";
}
export const query = signal("");
export const selectedId = signal<string | null>(null);
export const selectedChainKey = signal<string | null>(null);
export const drawer = signal<DrawerId>(null);
export const commandOpen = signal(false);
export const fillToken = signal(localStorage.getItem("fathom_token") || "");

export const boardItems = signal<BoardItem[]>([]);
export const crypto = signal<CryptoResponse | null>(null);
export const status = signal<StatusResponse | null>(null);
export const execState = signal<ExecResponse | null>(null);
export const overview = signal<OverviewResponse | null>(null);
export const chain = signal<ChainResponse | null>(null);
export const tapeFilter = signal<TapeFilter>("ALL");
export const loadError = signal<string | null>(null);

export const predQuotes = signal<Record<string, LiveQuote>>({});
export const cryptoQuotes = signal<Record<string, LiveQuote>>({});

export const polyConn = signal<ConnState>("OFF");
export const binanceConn = signal<ConnState>("OFF");

export const filteredItems = computed(() => {
  const q = query.value.trim().toLowerCase();
  const items = boardItems.value;
  if (!q) return items;
  return items.filter(
    (i) =>
      i.question.toLowerCase().includes(q) ||
      i.market_id.toLowerCase().includes(q) ||
      (i.tag || "").toLowerCase().includes(q),
  );
});

export const selectedItem = computed(() => {
  const id = selectedId.value;
  if (!id) return filteredItems.value[0] ?? null;
  return boardItems.value.find((i) => i.market_id === id) ?? filteredItems.value[0] ?? null;
});

export const selectedChainPair = computed(() => {
  const key = selectedChainKey.value;
  const pairs = chain.value?.pairs ?? [];
  if (!pairs.length) return null;
  if (!key) return pairs[0] ?? null;
  return (
    pairs.find((p) => `${p.chain_id}:${p.pair_address}` === key) ?? pairs[0] ?? null
  );
});

export function setFillToken(token: string) {
  fillToken.value = token;
  localStorage.setItem("fathom_token", token);
}

export type FillDraft = {
  venue: string;
  market_id: string;
  side: string;
  price: string;
  qty: string;
  fee_usd: string;
  decision_id: string;
  forecast_id: string;
};

export const fillDraft = signal<FillDraft>({
  venue: "polymarket",
  market_id: "",
  side: "yes",
  price: "",
  qty: "",
  fee_usd: "0",
  decision_id: "",
  forecast_id: "",
});

/** Open the fill drawer, prefilled from the selected PRED market when there is one. */
export function openFill() {
  const it = selectedItem.value;
  if (it) {
    fillDraft.value = {
      ...fillDraft.value,
      market_id: it.market_id,
      decision_id: it.decision ? String(it.decision.id) : "",
      forecast_id: it.forecast ? String(it.forecast.id) : "",
      price: String(displayMid(it) ?? ""),
    };
  }
  drawer.value = "fill";
}

export function bumpQuote(
  map: typeof predQuotes,
  key: string,
  patch: Partial<LiveQuote>,
) {
  const now = Date.now();
  const prev = map.value[key];
  map.value = {
    ...map.value,
    [key]: {
      mid: patch.mid ?? prev?.mid ?? null,
      bid: patch.bid ?? prev?.bid ?? null,
      ask: patch.ask ?? prev?.ask ?? null,
      last: patch.last ?? prev?.last ?? null,
      updatedAt: now,
      flashUntil: now + 450,
    },
  };
}

export function displayMid(item: BoardItem): number | null {
  const live = predQuotes.value[item.yes_token_id || ""]?.mid;
  if (live != null) return live;
  return item.m ?? item.yes_price ?? null;
}

export function displayEdge(item: BoardItem): number | null {
  return liveEdge(item.p, displayMid(item));
}

export function displayDelta(item: BoardItem): number | null {
  const live = displayMid(item);
  const base = item.yes_price;
  if (live == null || base == null) return null;
  return live - base;
}
