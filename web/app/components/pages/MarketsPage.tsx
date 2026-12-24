import { signal } from "@preact/signals";
import { execState, marketsSub, openFill, tapeFilter, type MarketLane } from "../../store";
import { ChainView } from "../views/ChainView";
import { CryptoView } from "../views/CryptoView";
import { PredView } from "../views/PredView";

const MARKET_LANES: MarketLane[] = ["PRED", "CRYPTO", "CHAIN"];

const predSort = signal<"edge" | "m" | "ttl">("edge");
const cryptoSym = signal("BTCUSDT");

export function MarketsPage() {
  const sub = marketsSub.value;
  const execOrders = (execState.value?.orders ?? []).filter((o) => {
    const orderLane = String(o.lane || "");
    return !orderLane || orderLane === sub;
  });

  return (
    <div class="markets">
      <div class="subbar">
        <nav class="subtabs" aria-label="market lanes">
          {MARKET_LANES.map((l) => (
            <button
              type="button"
              key={l}
              class={sub === l ? "active" : ""}
              onClick={() => (marketsSub.value = l)}
            >
              {l}
            </button>
          ))}
        </nav>
        {sub !== "CHAIN" ? (
          <div class="subtabs" aria-label="tape filter">
            {(["ALL", "EXEC"] as const).map((f) => (
              <button
                type="button"
                key={f}
                class={tapeFilter.value === f ? "active" : ""}
                onClick={() => (tapeFilter.value = f)}
              >
                {f === "ALL" ? "Markets" : "Our orders"}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      <div class="main">
        {sub === "PRED" ? (
          <PredView
            predSort={predSort.value}
            setPredSort={(next) => (predSort.value = next)}
            execOrders={execOrders}
            onFill={openFill}
          />
        ) : null}
        {sub === "CRYPTO" ? (
          <CryptoView
            symbol={cryptoSym.value}
            setSymbol={(next) => (cryptoSym.value = next)}
            execOrders={execOrders}
          />
        ) : null}
        {sub === "CHAIN" ? <ChainView /> : null}
      </div>
    </div>
  );
}
