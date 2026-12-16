import { EmptyState } from "../EmptyState";
import { ChainInspector } from "../inspectors/ChainInspector";
import { fmtNum } from "../../lib/edge";
import { chain, overview, selectedChainKey, selectedChainPair } from "../../store";

export function ChainView() {
  return (
    <>
      <aside class="watch">
        <div class="section-h">PAIRS</div>
        {(chain.value?.pairs ?? []).length === 0 ? (
          <EmptyState title="NO_PAIRS" reason={overview.value?.empty_reasons.CHAIN} />
        ) : (
          <ul>
            {(chain.value?.pairs ?? []).map((pair) => {
              const key = `${pair.chain_id}:${pair.pair_address}`;
              return (
                <li
                  key={key}
                  class={selectedChainKey.value === key ? "active" : ""}
                  onClick={() => {
                    selectedChainKey.value = key;
                  }}
                >
                  <div class="q">
                    {String(pair.base_symbol)}/{String(pair.quote_symbol)}
                  </div>
                  <div class="meta">
                    {String(pair.chain_id)} · vol {fmtNum(Number(pair.volume_h24), 0)}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </aside>
      <section class="tape">
        <div class="tape-head">
          <span>SIGNAL</span>
          <span class="num">KIND</span>
          <span class="num">SCORE</span>
          <span class="num">CHAIN</span>
        </div>
        {(chain.value?.signals ?? []).length === 0 ? (
          <EmptyState title="NO_SIGNALS" reason={overview.value?.empty_reasons.CHAIN} />
        ) : (
          (chain.value?.signals ?? []).map((signal) => (
            <div
              key={String(signal.id)}
              class="row"
              onClick={() => {
                selectedChainKey.value = `${signal.chain_id}:${signal.pair_address}`;
              }}
            >
              <span class="q">{String(signal.reason)}</span>
              <span class="num">{String(signal.kind)}</span>
              <span class="num">{fmtNum(Number(signal.score), 2)}</span>
              <span class="num">{String(signal.chain_id)}</span>
            </div>
          ))
        )}
      </section>
      <aside class="inspector">
        <div class="section-h">INSPECTOR</div>
        <ChainInspector pair={selectedChainPair.value} signals={chain.value?.signals ?? []} />
      </aside>
    </>
  );
}
