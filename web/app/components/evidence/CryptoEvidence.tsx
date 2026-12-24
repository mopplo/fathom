import type { BacktestRun, OverviewResponse } from "../../api";
import { fmtSigned } from "../../lib/edge";
import { openMarket } from "../../store";
import { EmptyState } from "../EmptyState";

function reportNum(report: Record<string, unknown> | null, key: string): number | null {
  const v = report?.[key];
  return v == null || !Number.isFinite(Number(v)) ? null : Number(v);
}

export function CryptoEvidence({
  overview,
  runs,
  runsError,
}: {
  overview: OverviewResponse | null;
  runs: BacktestRun[];
  runsError: string | null;
}) {
  const rows = overview?.ai_edge?.crypto ?? [];
  return (
    <section class="ov-card ev-section" id="ev-crypto">
      <div class="section-h-bar">
        <span>CRYPTO · DO THE RULES BEAT BUYING AND HOLDING?</span>
        <button type="button" class="link-btn" onClick={() => openMarket("CRYPTO")}>
          Markets
        </button>
      </div>
      <div class="ev-grid-2">
        <div>
          <div class="ev-sub">Latest backtest vs buy and hold, after costs</div>
          {rows.length === 0 ? (
            <EmptyState title="No CRYPTO strategies" reason={overview?.empty_reasons.CRYPTO} />
          ) : (
            <table class="desk-table">
              <thead>
                <tr>
                  <th>strategy</th>
                  <th class="num">pnl</th>
                  <th class="num">buy &amp; hold</th>
                  <th class="num">excess</th>
                  <th class="num">trades</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.strategy}>
                    <td>{r.strategy.replace(/_paper$/, "")}</td>
                    <td class={`num ${(r.pnl ?? 0) >= 0 ? "ok" : "bad"}`}>
                      {r.pnl == null ? "—" : fmtSigned(r.pnl, 2)}
                    </td>
                    <td class="num muted">
                      {r.benchmark_pnl == null ? "—" : fmtSigned(r.benchmark_pnl, 2)}
                    </td>
                    <td
                      class={`num ${r.excess_pnl == null ? "muted" : r.excess_pnl >= 0 ? "ok" : "bad"}`}
                    >
                      {r.excess_pnl == null ? "no backtest" : fmtSigned(r.excess_pnl, 2)}
                    </td>
                    <td class="num">{r.trades ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p class="meta ev-note">
            Sitting in cash during a falling market is not an edge: promotion needs positive pnl and
            positive excess.
          </p>
        </div>
        <div>
          <div class="ev-sub">Backtest runs</div>
          {runsError ? <p class="bad">{runsError}</p> : null}
          {runs.length === 0 ? (
            <EmptyState title="No backtests yet" reason="Run fathom-backtest after the history backfill" />
          ) : (
            <table class="desk-table">
              <thead>
                <tr>
                  <th>strategy</th>
                  <th>version</th>
                  <th class="num">pnl</th>
                  <th class="num">sharpe</th>
                  <th class="num">max dd</th>
                  <th class="num">run</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => {
                  const pnl = reportNum(run.report, "pnl");
                  const sharpe = reportNum(run.report, "sharpe");
                  const dd = reportNum(run.report, "max_drawdown");
                  return (
                    <tr key={run.id}>
                      <td>{run.strategy}</td>
                      <td class="muted">{run.strategy_version || "—"}</td>
                      <td class={`num ${pnl == null ? "muted" : pnl >= 0 ? "ok" : "bad"}`}>
                        {pnl == null ? "—" : fmtSigned(pnl, 2)}
                      </td>
                      <td class="num">{sharpe == null ? "—" : sharpe.toFixed(2)}</td>
                      <td class="num">{dd == null ? "—" : `${(dd * 100).toFixed(1)}%`}</td>
                      <td class="num muted">{run.created_at.slice(0, 10)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </section>
  );
}
