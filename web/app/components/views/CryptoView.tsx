import { EmptyState } from "../EmptyState";
import { CryptoInspector } from "../inspectors/CryptoInspector";
import { fmtNum } from "../../lib/edge";
import { binanceConn, crypto, cryptoQuotes, overview, tapeFilter } from "../../store";

function connClass(state: string) {
  if (state === "LIVE") return "ok";
  if (state === "STALE" || state === "RECONNECTING") return "warn";
  return "bad";
}

export function CryptoView({
  symbol,
  setSymbol,
  execOrders,
}: {
  symbol: string;
  setSymbol: (next: string) => void;
  execOrders: Array<Record<string, unknown>>;
}) {
  return (
    <>
      <section class="tape">
        {tapeFilter.value === "EXEC" ? (
          <>
            <div class="tape-head">
              <span>EXEC</span>
              <span class="num">SIDE</span>
              <span class="num">STATUS</span>
              <span class="num">MODE</span>
              <span class="num">QTY</span>
              <span class="num">PX</span>
            </div>
            {execOrders.length === 0 ? (
              <EmptyState title="NO_EXEC" reason={overview.value?.empty_reasons.CRYPTO} />
            ) : (
              execOrders.map((order) => (
                <div key={String(order.id)} class="row">
                  <span class="q">
                    {String(order.strategy)} · {String(order.symbol_or_market)}
                  </span>
                  <span class="num">{String(order.side)}</span>
                  <span class="num">{String(order.status)}</span>
                  <span class="num">{String(order.mode)}</span>
                  <span class="num">{fmtNum(Number(order.qty), 6)}</span>
                  <span class="num">{fmtNum(Number(order.limit_price), 2)}</span>
                </div>
              ))
            )}
          </>
        ) : (
          <>
            <div class="tape-head">
              <span>SYMBOL</span>
              <span class="num">LAST</span>
              <span class="num">POS</span>
              <span class="num">AVG</span>
              <span class="num">EQ</span>
              <span class="num">WS</span>
            </div>
            {(crypto.value?.symbols ?? ["BTCUSDT", "ETHUSDT"]).map((sym) => {
              const quote = cryptoQuotes.value[sym];
              const position = (crypto.value?.positions ?? []).find((row) => row.symbol === sym);
              const flashing = Boolean(quote && quote.flashUntil > Date.now());
              return (
                <div
                  key={sym}
                  class={`row ${symbol === sym ? "active" : ""} ${flashing ? "flash-up" : ""}`}
                  onClick={() => setSymbol(sym)}
                >
                  <span class="q">{sym}</span>
                  <span class="num">{fmtNum(quote?.last ?? quote?.mid, 2)}</span>
                  <span class="num">{position ? fmtNum(Number(position.qty), 6) : "—"}</span>
                  <span class="num">{position ? fmtNum(Number(position.avg_price), 2) : "—"}</span>
                  <span class="num">{fmtNum(crypto.value?.equity_usd, 2)}</span>
                  <span class={`num ${connClass(binanceConn.value)}`}>{binanceConn.value}</span>
                </div>
              );
            })}
          </>
        )}
      </section>
      <aside class="inspector">
        <div class="section-h">INSPECTOR</div>
        <CryptoInspector
          symbol={symbol}
          position={(crypto.value?.positions ?? []).find((row) => row.symbol === symbol)}
        />
      </aside>
    </>
  );
}
