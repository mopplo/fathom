import type { ChainResponse, OverviewResponse } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { lane, selectedChainKey, selectedId } from "../../store";
import { EmptyState } from "../EmptyState";

function pct(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const p = v * 100;
  return `${p > 0 ? "+" : ""}${p.toFixed(digits)}%`;
}

export function AiEvidenceGrid({
  overview,
  chain,
}: {
  overview: OverviewResponse | null;
  chain: ChainResponse | null;
}) {
  const pred = overview?.ai_edge?.pred;
  const cryptoRows = overview?.ai_edge?.crypto ?? [];
  const chainRows = overview?.ai_edge?.chain ?? [];
  const liveSignals = (chain?.signals ?? []).slice(0, 2);
  const predSkillPct = pred?.skill != null ? pred.skill * 100 : null;
  const shrinkPct = pred ? Math.round(pred.shrinkage_w * 100) : 100;
  const skillCi =
    pred?.skill_ci_low != null && pred?.skill_ci_high != null
      ? `95% CI ${(pred.skill_ci_low * 100).toFixed(1)}% to ${(pred.skill_ci_high * 100).toFixed(1)}%`
      : null;

  return (
    <>
      <section class="ov-card">
        <div class="section-h-bar">
          <span>PRED · AI VS MARKET BRIER</span>
          <button type="button" class="link-btn" onClick={() => (lane.value = "PRED")}>
            1 PRED
          </button>
        </div>
        <div class="evidence-kv">
          <div>
            <span class="muted">SETTLED N</span>
            <strong>{pred?.n ?? overview?.calibration.n ?? 0}</strong>
          </div>
          <div>
            <span class="muted">AI / MKT BRIER</span>
            <strong>
              {fmtNum(pred?.brier_ai ?? overview?.calibration.mean_brier_ai, 3)} /{" "}
              {fmtNum(pred?.brier_market ?? overview?.calibration.mean_brier_market, 3)}
            </strong>
          </div>
          <div>
            <span class="muted">SKILL</span>
            <strong class={(predSkillPct ?? 0) > 0 ? "ok" : "bad"}>
              {predSkillPct == null ? "—" : `${predSkillPct >= 0 ? "+" : ""}${predSkillPct.toFixed(1)}%`}
            </strong>
            {skillCi ? <span class="muted cell-sub">{skillCi}</span> : null}
          </div>
          <div>
            <span class="muted">SHRINK WEIGHT</span>
            <strong class={shrinkPct === 0 ? "warn" : "ok"}>{shrinkPct}%</strong>
          </div>
        </div>

        {(pred?.top_positive ?? []).length === 0 ? (
          <div class="gate-note">
            {pred?.status === "blocked_negative_skill"
              ? "Gate active: AI Brier exceeds market consensus. Shrinkage weight is 0% (no new orders); scan continues recording forecasts."
              : pred?.status === "blocked_uncertain"
                ? "Gate active: AI looks better than the market, but the 95% interval still includes zero. No new orders until it clears."
                : "0 candidates exceed 1.5% round-trip cost after shrinkage."}
          </div>
        ) : (
          <ul class="ov-list compact">
            {(pred?.top_positive ?? []).map((item) => (
              <li
                key={item.market_id}
                onClick={() => {
                  selectedId.value = item.market_id;
                  lane.value = "PRED";
                }}
              >
                <div class="q">{item.question}</div>
                <div class="meta">
                  {item.side} · cal {fmtNum(item.p_cal, 2)} vs mkt {fmtNum(item.m, 2)} · net{" "}
                  <span class="ok">{fmtSigned(item.net_edge, 3)}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section class="ov-card">
        <div class="section-h-bar">
          <span>CRYPTO · VS BUY &amp; HOLD</span>
          <button type="button" class="link-btn" onClick={() => (lane.value = "CRYPTO")}>
            2 CRYPTO
          </button>
        </div>
        {cryptoRows.length === 0 ? (
          <EmptyState title="No CRYPTO controls" reason={overview?.empty_reasons.CRYPTO} />
        ) : (
          <table class="desk-table">
            <thead>
              <tr>
                <th>strategy</th>
                <th class="num">strat pnl</th>
                <th class="num">B&amp;H</th>
                <th class="num">excess</th>
                <th class="num">n</th>
              </tr>
            </thead>
            <tbody>
              {cryptoRows.map((r) => (
                <tr key={r.strategy} onClick={() => (lane.value = "STRATEGIES")}>
                  <td>{r.strategy.replace(/_paper$/, "")}</td>
                  <td class={`num ${(r.pnl ?? 0) >= 0 ? "ok" : "bad"}`}>
                    {r.pnl == null ? "—" : fmtSigned(r.pnl, 2)}
                  </td>
                  <td class="num muted">
                    {r.benchmark_pnl == null ? "—" : fmtSigned(r.benchmark_pnl, 2)}
                  </td>
                  <td
                    class={`num ${
                      r.excess_pnl == null ? "muted" : r.excess_pnl >= 0 ? "ok" : "bad"
                    }`}
                  >
                    {r.excess_pnl == null ? "run bt" : fmtSigned(r.excess_pnl, 2)}
                  </td>
                  <td class="num">{r.trades ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div class="meta" style={{ marginTop: "0.45rem" }}>
          today orders <strong>{fmtNum(overview?.funnel.orders_today, 0)}</strong> · fills{" "}
          <strong>{fmtNum(overview?.funnel.fills_today, 0)}</strong> · closed-bar evaluation
        </div>
      </section>

      <section class="ov-card">
        <div class="section-h-bar">
          <span>CHAIN · 7D FORWARD RETURNS</span>
          <button type="button" class="link-btn" onClick={() => (lane.value = "CHAIN")}>
            3 CHAIN
          </button>
        </div>
        {chainRows.length === 0 ? (
          <EmptyState title="No CHAIN signals (7d)" reason={overview?.empty_reasons.CHAIN} />
        ) : (
          <>
            <table class="desk-table">
              <thead>
                <tr>
                  <th>signal</th>
                  <th class="num">7d</th>
                  <th class="num">+1h</th>
                  <th class="num">+4h</th>
                  <th class="num">+24h</th>
                </tr>
              </thead>
              <tbody>
                {chainRows.map((row) => (
                  <tr key={row.kind} onClick={() => (lane.value = "CHAIN")}>
                    <td>{row.kind}</td>
                    <td class="num">{row.total}</td>
                    {(
                      [
                        [row.n_1h, row.median_ret_1h, row.mean_ret_1h, row.win_rate_1h],
                        [row.n_4h, row.median_ret_4h, row.mean_ret_4h, row.win_rate_4h],
                        [row.n_24h, row.median_ret_24h, row.mean_ret_24h, row.win_rate_24h],
                      ] as const
                    ).map(([n, med, mean, win], idx) => {
                      const v = med ?? mean;
                      return (
                        <td
                          key={idx}
                          class={`num ${n === 0 ? "muted" : (v ?? 0) >= 0 ? "ok" : "bad"}`}
                          title={
                            n > 0
                              ? `n=${n} · median ${pct(med)} · mean ${pct(mean)} · win ${
                                  win != null ? Math.round(win * 100) : "—"
                                }%`
                              : "awaiting horizon"
                          }
                        >
                          {n > 0 ? (
                            <>
                              {pct(v)}
                              <span class="muted cell-sub">
                                {win != null ? `${Math.round(win * 100)}%` : ""}
                              </span>
                            </>
                          ) : (
                            "wait"
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <div class="meta" style={{ marginTop: "0.35rem" }}>
              median return · win rate · gross of DEX fees and slippage; delisted pairs drop out
            </div>
          </>
        )}
        {liveSignals.length > 0 ? (
          <ul class="ov-list compact" style={{ marginTop: "0.35rem" }}>
            {liveSignals.map((s) => (
              <li
                key={String(s.id)}
                onClick={() => {
                  selectedChainKey.value = `${s.chain_id}:${s.pair_address}`;
                  lane.value = "CHAIN";
                }}
              >
                <div class="meta">
                  <strong>{String(s.kind)}</strong> · {String(s.chain_id)} · {String(s.reason)}
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </>
  );
}
