import type { OverviewResponse } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { cryptoQuotes, openMarket, selectedId } from "../../store";
import { EmptyState } from "../EmptyState";
import { MarkTime } from "./MarkTime";

function fmtAge(hours: number | null): string {
  if (hours == null || !Number.isFinite(hours)) return "—";
  if (hours < 24) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

export function PositionsTable({ overview }: { overview: OverviewResponse | null }) {
  const positions = overview?.open_positions ?? [];
  const openCount = positions.filter((p) => !p.dust).length;
  const liveCrypto = cryptoQuotes.value;

  return (
    <section class="ov-card">
      <div class="section-h-bar">
        <span>OPEN POSITIONS ({openCount})</span>
        <span class="muted">live mark · click to open the market</span>
      </div>
      {!overview ? (
        <EmptyState title="Loading…" />
      ) : positions.length === 0 ? (
        <EmptyState title="No open positions" reason="Capital stays in cash until a strategy fires" />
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
            {positions.map((p) => {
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
                      openMarket("PRED");
                    } else {
                      openMarket("CRYPTO");
                    }
                  }}
                >
                  <td>
                    <div class="pos-title">{p.title}</div>
                    <div class="meta">
                      {p.strategy} · qty {fmtNum(p.qty, p.lane === "PRED" ? 1 : 4)}
                    </div>
                    <MarkTime position={p} />
                  </td>
                  <td>
                    {p.dust ? <span class="dust-tag">零头</span> : p.side.toUpperCase()}
                  </td>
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
  );
}
