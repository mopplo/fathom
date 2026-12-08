import { bumpQuote, polyConn, predQuotes } from "../store";
import { parsePolymarketFrame } from "./parse";

const WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market";
const STALE_MS = 30_000;

export type PolyClient = {
  stop: () => void;
  setAssets: (ids: string[]) => void;
};

export function connectPolymarket(): PolyClient {
  let ws: WebSocket | null = null;
  let assets: string[] = [];
  let pingTimer: number | undefined;
  let staleTimer: number | undefined;
  let retry = 0;
  let stopped = false;
  let lastMsg = 0;

  const markStale = () => {
    if (stopped) return;
    if (Date.now() - lastMsg > STALE_MS && polyConn.value === "LIVE") {
      polyConn.value = "STALE";
    }
  };

  const subscribe = () => {
    if (!ws || ws.readyState !== WebSocket.OPEN || assets.length === 0) return;
    ws.send(
      JSON.stringify({
        assets_ids: assets,
        type: "market",
        initial_dump: true,
        level: 2,
        custom_feature_enabled: true,
      }),
    );
  };

  const connect = () => {
    if (stopped) return;
    polyConn.value = retry > 0 ? "RECONNECTING" : "OFF";
    ws = new WebSocket(WS_URL);
    ws.onopen = () => {
      retry = 0;
      polyConn.value = "LIVE";
      lastMsg = Date.now();
      subscribe();
      window.clearInterval(pingTimer);
      pingTimer = window.setInterval(() => {
        if (ws?.readyState === WebSocket.OPEN) ws.send("PING");
      }, 10_000);
    };
    ws.onmessage = (ev) => {
      lastMsg = Date.now();
      if (polyConn.value !== "LIVE") polyConn.value = "LIVE";
      if (typeof ev.data === "string" && ev.data === "PONG") return;
      try {
        const raw = JSON.parse(String(ev.data));
        for (const tick of parsePolymarketFrame(raw)) {
          bumpQuote(predQuotes, tick.assetId, {
            mid: tick.mid,
            bid: tick.bid,
            ask: tick.ask,
            last: tick.last,
          });
        }
      } catch {
        /* ignore malformed */
      }
    };
    ws.onclose = () => {
      window.clearInterval(pingTimer);
      if (stopped) return;
      polyConn.value = "RECONNECTING";
      const delay = Math.min(15_000, 500 * 2 ** retry);
      retry += 1;
      window.setTimeout(connect, delay);
    };
    ws.onerror = () => {
      ws?.close();
    };
  };

  staleTimer = window.setInterval(markStale, 5_000);
  connect();

  return {
    stop() {
      stopped = true;
      window.clearInterval(pingTimer);
      window.clearInterval(staleTimer);
      ws?.close();
      polyConn.value = "OFF";
    },
    setAssets(ids: string[]) {
      const next = [...new Set(ids.filter(Boolean))];
      const same =
        next.length === assets.length && next.every((id, i) => id === assets[i]);
      assets = next;
      if (!same) subscribe();
    },
  };
}
