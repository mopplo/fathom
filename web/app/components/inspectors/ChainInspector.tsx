import type { ChainPair } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";

export function ChainInspector({
  pair,
  signals,
}: {
  pair: ChainPair | null;
  signals: Array<Record<string, unknown>>;
}) {
  if (!pair) return <div class="placeholder">Select a pair</div>;
  const key = `${pair.chain_id}:${pair.pair_address}`;
  const related = signals.filter(
    (s) => `${s.chain_id}:${s.pair_address}` === key,
  );
  const buys = Number(pair.txns_h1_buys) || 0;
  const sells = Number(pair.txns_h1_sells) || 0;
  const total = buys + sells || 1;
  const url = String(pair.url || "");

  return (
    <div class="body">
      <h2>
        {String(pair.base_symbol)}/{String(pair.quote_symbol)}
      </h2>
      <div class="meta">
        {String(pair.chain_id)} · {String(pair.dex_id)} · {String(pair.pair_address).slice(0, 10)}…
      </div>
      <div class="kv">
        <span>price</span>
        <span>${fmtNum(Number(pair.price_usd), 6)}</span>
        <span>liq</span>
        <span>${fmtNum(Number(pair.liquidity_usd), 0)}</span>
        <span>fdv</span>
        <span>${fmtNum(Number(pair.fdv), 0)}</span>
        <span>vol 1h/24h</span>
        <span>
          {fmtNum(Number(pair.volume_h1), 0)} / {fmtNum(Number(pair.volume_h24), 0)}
        </span>
        <span>Δ m5/h1/h24</span>
        <span>
          {fmtSigned(Number(pair.price_change_m5))} / {fmtSigned(Number(pair.price_change_h1))} /{" "}
          {fmtSigned(Number(pair.price_change_h24))}
        </span>
      </div>
      <div class="section-h">buys vs sells (1h)</div>
      <div class="loss-bar">
        <span class="ok-bar" style={{ width: `${(buys / total) * 100}%` }} />
      </div>
      <div class="meta">
        buys {buys} · sells {sells}
      </div>
      <div class="section-h">signals</div>
      {related.length === 0 ? (
        <div class="muted">none in 24h</div>
      ) : (
        related.slice(0, 8).map((s) => (
          <div key={String(s.id)} class="meta">
            <strong>{String(s.kind)}</strong> · {String(s.reason)} · score {fmtNum(Number(s.score), 2)}
          </div>
        ))
      )}
      {url ? (
        <p class="prose" style={{ marginTop: "0.75rem" }}>
          <a href={url} target="_blank" rel="noreferrer">
            DexScreener ↗
          </a>
        </p>
      ) : null}
    </div>
  );
}
