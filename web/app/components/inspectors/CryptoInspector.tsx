import { useEffect, useState } from "preact/hooks";
import { fetchBinanceCloses, fetchBinanceDepth } from "../../api";
import { fmtNum } from "../../lib/edge";
import { sma } from "../../lib/sparkline";
import { cryptoQuotes } from "../../store";
import { DepthBars } from "../charts/DepthBars";
import { Sparkline } from "../charts/Sparkline";

export function CryptoInspector({
  symbol,
  position,
}: {
  symbol: string | null;
  position?: Record<string, unknown> | null;
}) {
  const [book, setBook] = useState<{ bids: [number, number][]; asks: [number, number][] }>({
    bids: [],
    asks: [],
  });
  const [closes, setCloses] = useState<number[]>([]);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    if (!symbol) return;
    (async () => {
      try {
        const [d, c] = await Promise.all([
          fetchBinanceDepth(symbol),
          fetchBinanceCloses(symbol, "1h", 60),
        ]);
        if (!alive) return;
        setBook(d);
        setCloses(c);
        setErr(null);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [symbol]);

  if (!symbol) return <div class="placeholder">Select a symbol</div>;

  const q = cryptoQuotes.value[symbol];
  const fast = sma(closes, 20).filter((x): x is number => x != null);
  const last = closes[closes.length - 1];
  const fastLast = fast[fast.length - 1];
  const slowLast = sma(closes, 50).filter((x): x is number => x != null).at(-1);
  const qty = position ? Number(position.qty) : 0;
  const avg = position ? Number(position.avg_price) : 0;
  const mark = q?.last ?? q?.mid ?? last ?? null;
  const upnl = mark != null && qty > 0 ? (mark - avg) * qty : null;

  return (
    <div class="body">
      <h2>{symbol}</h2>
      <div class="kv">
        <span>last</span>
        <span>{fmtNum(mark, 2)}</span>
        <span>pos</span>
        <span>{qty > 0 ? fmtNum(qty, 6) : "flat"}</span>
        <span>avg</span>
        <span>{qty > 0 ? fmtNum(avg, 2) : "—"}</span>
        <span>uPnL</span>
        <span class={upnl != null && upnl >= 0 ? "ok" : upnl != null ? "bad" : ""}>
          {upnl == null ? "—" : fmtNum(upnl, 2)}
        </span>
        <span>MA20/50</span>
        <span>
          {fmtNum(fastLast, 2)} / {fmtNum(slowLast, 2)}
        </span>
      </div>
      <div class="section-h">1h closes</div>
      <Sparkline values={closes} width={220} height={40} />
      <div class="section-h">depth</div>
      {err ? <div class="bad">{err}</div> : <DepthBars bids={book.bids} asks={book.asks} />}
    </div>
  );
}
