import { EmptyState } from "../EmptyState";
import { PredInspector } from "../inspectors/PredInspector";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { sourceLabel } from "../../lib/verdict";
import {
  displayDelta,
  displayEdge,
  displayMid,
  filteredItems,
  overview,
  predQuotes,
  selectedId,
  selectedItem,
  tapeFilter,
} from "../../store";

export function PredView({
  predSort,
  setPredSort,
  execOrders,
  onFill,
}: {
  predSort: "edge" | "m" | "ttl";
  setPredSort: (next: "edge" | "m" | "ttl") => void;
  execOrders: Array<Record<string, unknown>>;
  onFill: () => void;
}) {
  const predRows = [...filteredItems.value].sort((a, b) => {
    if (predSort === "m") return (displayMid(b) ?? 0) - (displayMid(a) ?? 0);
    if (predSort === "ttl") return (a.hours_to_end ?? 1e12) - (b.hours_to_end ?? 1e12);
    return (displayEdge(b) ?? -999) - (displayEdge(a) ?? -999);
  });
  return (
    <>
      <aside class="watch">
        <div class="section-h">WATCHLIST</div>
        <ul>
          {filteredItems.value.map((item) => (
            <li
              key={item.market_id}
              class={selectedItem.value?.market_id === item.market_id ? "active" : ""}
              onClick={() => {
                selectedId.value = item.market_id;
              }}
            >
              <div class="q">{item.question}</div>
              <div class="meta">
                {item.edge != null ? (
                  <span class={`chip ${(item.edge ?? 0) >= 0 ? "ok" : "bad"}`}>
                    edge {fmtSigned(item.edge)}
                  </span>
                ) : (
                  "no fcst"
                )}{" "}
                · m {fmtNum(displayMid(item))}
              </div>
            </li>
          ))}
        </ul>
      </aside>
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
              <EmptyState title="No PRED orders yet" reason={overview.value?.empty_reasons.PRED} />
            ) : (
              execOrders.map((order) => (
                <div key={String(order.id)} class="row">
                  <span class="q">
                    {String(order.strategy)} · {String(order.symbol_or_market)}
                    {order.reject_reason ? ` · ${String(order.reject_reason)}` : ""}
                  </span>
                  <span class="num">{String(order.side)}</span>
                  <span
                    class={`num ${order.status === "filled" ? "ok" : order.status === "rejected" ? "bad" : ""}`}
                  >
                    {String(order.status)}
                  </span>
                  <span class="num">{String(order.mode)}</span>
                  <span class="num">{fmtNum(Number(order.qty), 4)}</span>
                  <span class="num">{fmtNum(Number(order.limit_price), 4)}</span>
                </div>
              ))
            )}
          </>
        ) : filteredItems.value.length === 0 ? (
          <EmptyState title="No markets match" reason={overview.value?.empty_reasons.PRED} />
        ) : (
          <>
            <div class="tape-head pred-cols">
              <span>QUESTION</span>
              <span>CATEGORY</span>
              <span>SOURCE</span>
              <button
                type="button"
                class={predSort === "m" ? "active" : ""}
                onClick={() => setPredSort("m")}
              >
                M
              </button>
              <span class="num">ΔM</span>
              <span class="num">P</span>
              <button
                type="button"
                class={predSort === "edge" ? "active" : ""}
                onClick={() => setPredSort("edge")}
              >
                EDGE
              </button>
              <button
                type="button"
                class={predSort === "ttl" ? "active" : ""}
                onClick={() => setPredSort("ttl")}
              >
                TTL
              </button>
            </div>
            {predRows.map((item) => {
              const mid = displayMid(item);
              const delta = displayDelta(item);
              const edge = displayEdge(item);
              const quote = item.yes_token_id ? predQuotes.value[item.yes_token_id] : undefined;
              const flashing = Boolean(quote && quote.flashUntil > Date.now());
              const flashClass =
                flashing && delta != null ? (delta >= 0 ? "flash-up" : "flash-down") : "";
              return (
                <div
                  key={item.market_id}
                  class={`row pred-cols ${selectedItem.value?.market_id === item.market_id ? "active" : ""} ${flashClass}`}
                  onClick={() => {
                    selectedId.value = item.market_id;
                  }}
                >
                  <span class="q">{item.question}</span>
                  <span class="muted cell-clip">{item.tag || "—"}</span>
                  <span
                    class="muted cell-clip"
                    title={
                      item.forecast
                        ? [item.forecast.prompt_version, item.forecast.model].filter(Boolean).join(" · ")
                        : ""
                    }
                  >
                    {item.forecast
                      ? `${sourceLabel(item.forecast.prompt_version, true)} ${item.forecast.prompt_version ?? ""}`.trim()
                      : "—"}
                  </span>
                  <span class="num">{fmtNum(mid)}</span>
                  <span class={`num ${delta != null && delta >= 0 ? "ok" : delta != null ? "bad" : ""}`}>
                    {fmtSigned(delta)}
                  </span>
                  <span class="num">{fmtNum(item.p)}</span>
                  <span class={`num ${edge != null && edge >= 0 ? "ok" : edge != null ? "bad" : ""}`}>
                    {fmtSigned(edge)}
                  </span>
                  <span class="num muted">
                    {item.hours_to_end == null ? "—" : `${item.hours_to_end.toFixed(0)}h`}
                  </span>
                </div>
              );
            })}
          </>
        )}
      </section>
      <aside class="inspector">
        <div class="section-h">INSPECTOR</div>
        <PredInspector item={selectedItem.value} onFill={onFill} />
      </aside>
    </>
  );
}
