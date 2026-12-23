import type { OverviewResponse } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { cryptoQuotes, lane, selectedId } from "../../store";
import { EmptyState } from "../EmptyState";

function fmtAge(hours: number | null): string {
  if (hours == null || !Number.isFinite(hours)) return "—";
  if (hours < 24) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

export function RiskAndPromotion({ overview }: { overview: OverviewResponse | null }) {
  const openPositions = overview?.open_positions ?? [];
  const promotions = overview?.promotion ?? [];
  const orders = overview?.recent_orders ?? [];
  const liveCrypto = cryptoQuotes.value;

  return (
    <div class="desk-bottom-grid">
      <section class="ov-card">
        <div class="section-h-bar">
          <span>OPEN RISK EXPOSURE ({openPositions.length})</span>
          <span class="muted">resolved market names · live mark</span>
        </div>
        {openPositions.length === 0 ? (
          <EmptyState
            title="0 open positions"
            reason="Capital sits in cash until calibrated edge or trend rules fire"
          />
        ) : (
          <table class="desk-table">
            <thead>
              <tr>
                <th>instrument</th>
                <th>side</th>
                <th class="num">cost</th>
                <th class="num">mark</th>
                <th class="num">unreal</th>
                <th class="num">age</th>
              </tr>
            </thead>
            <tbody>
              {openPositions.map((p) => {
                const wsPx = p.lane === "CRYPTO" ? liveCrypto[p.symbol_or_market]?.last : null;
                const mark = wsPx != null && Number.isFinite(wsPx) ? wsPx : p.mark_price;
                const unreal = (mark - p.avg_price) * p.qty;
                const digits = p.lane === "PRED" ? 3 : mark >= 100 ? 2 : 4;
                return (
                  <tr
                    key={`${p.strategy}:${p.symbol_or_market}:${p.side}`}
                    onClick={() => {
                      if (p.lane === "PRED") {
                        selectedId.value = p.symbol_or_market;
                        lane.value = "PRED";
                      } else {
                        lane.value = "CRYPTO";
                      }
                    }}
                  >
                    <td>
                      <div class="pos-title">{p.title}</div>
                      <div class="meta">
                        {p.strategy} · qty {fmtNum(p.qty, p.lane === "PRED" ? 1 : 4)}
                      </div>
                    </td>
                    <td>{p.side.toUpperCase()}</td>
                    <td class="num">{fmtNum(p.avg_price, digits)}</td>
                    <td class="num">{fmtNum(mark, digits)}</td>
                    <td class={`num ${unreal >= 0 ? "ok" : "bad"}`}>{fmtSigned(unreal, 2)}</td>
                    <td class="num muted">{fmtAge(p.age_hours)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      <div class="desk-right-stack">
        <section class="ov-card">
          <div class="section-h-bar">
            <span>PROMOTION GATE</span>
            <button type="button" class="link-btn" onClick={() => (lane.value = "STRATEGIES")}>
              4 STRATEGIES
            </button>
          </div>
          {promotions.length === 0 ? (
            <EmptyState title="No strategy gates" reason="Configure exec_controls to track readiness" />
          ) : (
            <table class="desk-table">
              <thead>
                <tr>
                  <th>strategy</th>
                  <th>stage</th>
                  <th class="num">samples</th>
                  <th class="num">max dd</th>
                  <th>vs bench</th>
                </tr>
              </thead>
              <tbody>
                {promotions.map((row) => (
                  <tr key={row.strategy} onClick={() => (lane.value = "STRATEGIES")}>
                    <td>{row.strategy}</td>
                    <td>
                      <span
                        class={`chip ${
                          row.stage === "READY" || row.stage === "LIVE" ? "ok" : "muted"
                        }`}
                      >
                        {row.stage}
                      </span>
                    </td>
                    <td class="num">
                      {row.samples} / {row.min_samples}
                    </td>
                    <td class="num">
                      {row.max_drawdown_pct == null
                        ? `— / ${row.limit_drawdown_pct}%`
                        : `${row.max_drawdown_pct.toFixed(1)}% / ${row.limit_drawdown_pct}%`}
                    </td>
                    <td class={row.edge_ok ? "ok" : "muted"}>{row.edge_ok ? "PASS" : "HOLD"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section class="ov-card">
          <div class="section-h-bar">
            <span>RECENT EXEC BLOTTER</span>
            <span class="muted">duplicate rejections collapsed</span>
          </div>
          {orders.length === 0 ? (
            <EmptyState title="No exec orders yet" reason="Fly runner logs orders when a strategy fires" />
          ) : (
            <ul class="ov-list compact">
              {orders.slice(0, 6).map((o) => {
                const count = Number(o.repeat_count ?? 1);
                const status = String(o.status ?? "");
                const title = String(o.title || o.symbol_or_market || "");
                return (
                  <li key={String(o.id)} onClick={() => (lane.value = "STRATEGIES")}>
                    <div class="blotter-line">
                      <span class="blotter-main">
                        <strong>{String(o.strategy)}</strong> · {title}
                        {o.reject_reason ? (
                          <span class="bad"> ({String(o.reject_reason)})</span>
                        ) : null}
                      </span>
                      <span class="blotter-tags">
                        {count > 1 ? <span class="chip warn-chip">x{count}</span> : null}
                        <span class="muted">{String(o.side)}</span>
                        <span
                          class={
                            status === "filled" ? "ok" : status === "rejected" ? "bad" : "muted"
                          }
                        >
                          {status}
                        </span>
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
