import type { BoardItem, ChainResponse, ExecResponse, OverviewResponse } from "../api";
import { fmtNum, fmtSigned } from "../lib/edge";
import { lane, selectedChainKey, selectedId } from "../store";
import { EquityCurve } from "./charts/EquityCurve";
import { EmptyState } from "./EmptyState";

export function Overview({
  overview,
  boardItems,
  chain,
  execState,
}: {
  overview: OverviewResponse | null;
  boardItems: BoardItem[];
  chain: ChainResponse | null;
  execState: ExecResponse | null;
}) {
  const topPred = [...boardItems]
    .filter((i) => i.edge != null)
    .sort((a, b) => Math.abs(b.edge ?? 0) - Math.abs(a.edge ?? 0))
    .slice(0, 3);
  const topChain = (chain?.signals ?? []).slice(0, 3);
  const firstSeries = Object.values(execState?.equity_series ?? {})[0] ?? [];

  return (
    <div class="overview">
      <section class="ov-card">
        <div class="section-h">PRED · top edge</div>
        <div class="meta">
          today cand <strong>{fmtNum(overview?.funnel.candidates_today, 0)}</strong>
          {" · "}
          fcst <strong>{fmtNum(overview?.funnel.forecasts_today, 0)}</strong>
        </div>
        {topPred.length === 0 ? (
          <EmptyState title="No PRED opportunities" reason={overview?.empty_reasons.PRED} />
        ) : (
          <ul class="ov-list">
            {topPred.map((i) => (
              <li
                key={i.market_id}
                onClick={() => {
                  selectedId.value = i.market_id;
                  lane.value = "PRED";
                }}
              >
                <div class="q">{i.question}</div>
                <div class="meta">
                  edge <span class={(i.edge ?? 0) >= 0 ? "ok" : "bad"}>{fmtSigned(i.edge)}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section class="ov-card">
        <div class="section-h">CRYPTO · paper</div>
        <div class="meta">
          BTC/ETH MA crossover · today orders{" "}
          <strong>{fmtNum(overview?.funnel.orders_today, 0)}</strong>
        </div>
        <EmptyState title="Waiting for MA cross" reason={overview?.empty_reasons.CRYPTO} />
      </section>

      <section class="ov-card">
        <div class="section-h">CHAIN · signals</div>
        {topChain.length === 0 ? (
          <EmptyState title="No CHAIN signals" reason={overview?.empty_reasons.CHAIN} />
        ) : (
          <ul class="ov-list">
            {topChain.map((s) => (
              <li
                key={String(s.id)}
                onClick={() => {
                  selectedChainKey.value = `${s.chain_id}:${s.pair_address}`;
                  lane.value = "CHAIN";
                }}
              >
                <div class="q">
                  {String(s.kind)} · {String(s.chain_id)}
                </div>
                <div class="meta">{String(s.reason)}</div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section class="ov-card wide">
        <div class="section-h">EQUITY (paper)</div>
        <EquityCurve series={firstSeries} width={420} height={72} />
      </section>

      <section class="ov-card wide">
        <div class="section-h">RECENT EXEC</div>
        {(overview?.recent_orders ?? []).length === 0 ? (
          <EmptyState title="No exec orders yet" reason="Fly paper ticks with 0 signals until a rule fires" />
        ) : (
          <div class="tape">
            {(overview?.recent_orders ?? []).map((o) => (
              <div key={String(o.id)} class="row">
                <span class="q">
                  {String(o.strategy)} · {String(o.symbol_or_market)}
                  {o.reject_reason ? ` · ${String(o.reject_reason)}` : ""}
                </span>
                <span class="num">{String(o.side)}</span>
                <span class={`num ${o.status === "filled" ? "ok" : o.status === "rejected" ? "bad" : ""}`}>
                  {String(o.status)}
                </span>
                <span class="num">{String(o.mode)}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section class="ov-card">
        <div class="section-h">CALIBRATION</div>
        <div class="kv">
          <span>n</span>
          <span>{overview?.calibration.n ?? 0}</span>
          <span>brier AI</span>
          <span>{fmtNum(overview?.calibration.mean_brier_ai, 4)}</span>
          <span>brier mkt</span>
          <span>{fmtNum(overview?.calibration.mean_brier_market, 4)}</span>
          <span>AI better?</span>
          <span>
            {overview?.calibration.ai_beats_market == null
              ? "—"
              : overview.calibration.ai_beats_market
                ? "YES"
                : "NO"}
          </span>
        </div>
      </section>
    </div>
  );
}
