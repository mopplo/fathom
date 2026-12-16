import { binanceConn, bumpQuote, cryptoQuotes } from "../store";
import { parseBinanceTrade } from "./parse";

const STALE_MS = 30_000;

export type BinanceClient = {
  stop: () => void;
};

export function connectBinance(symbols = ["btcusdt", "ethusdt"]): BinanceClient {
  const streams = symbols.map((s) => `${s}@trade`).join("/");
  const url = `wss://data-stream.binance.vision/stream?streams=${streams}`;
  let ws: WebSocket | null = null;
  let retry = 0;
  let stopped = false;
  let lastMsg = 0;
  let staleTimer: number | undefined;

  const connect = () => {
    if (stopped) return;
    binanceConn.value = retry > 0 ? "RECONNECTING" : "OFF";
    ws = new WebSocket(url);
    ws.onopen = () => {
      retry = 0;
      binanceConn.value = "LIVE";
      lastMsg = Date.now();
    };
    ws.onmessage = (ev) => {
      lastMsg = Date.now();
      if (binanceConn.value !== "LIVE") binanceConn.value = "LIVE";
      try {
        const trade = parseBinanceTrade(JSON.parse(String(ev.data)));
        if (!trade) return;
        bumpQuote(cryptoQuotes, trade.symbol, {
          mid: trade.price,
          last: trade.price,
          bid: null,
          ask: null,
        });
      } catch {
        /* ignore */
      }
    };
    ws.onclose = () => {
      if (stopped) return;
      binanceConn.value = "RECONNECTING";
      const delay = Math.min(15_000, 500 * 2 ** retry);
      retry += 1;
      window.setTimeout(connect, delay);
    };
    ws.onerror = () => ws?.close();
  };

  staleTimer = window.setInterval(() => {
    if (!stopped && Date.now() - lastMsg > STALE_MS && binanceConn.value === "LIVE") {
      binanceConn.value = "STALE";
    }
  }, 5_000);

  connect();
  return {
    stop() {
      stopped = true;
      window.clearInterval(staleTimer);
      ws?.close();
      binanceConn.value = "OFF";
    },
  };
}
