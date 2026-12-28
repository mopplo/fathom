import { useState } from "preact/hooks";
import type { ExecResponse, OverviewResponse } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { EquityCurve } from "../charts/EquityCurve";

function usd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = v < 0 ? "-" : "";
  return `${sign}$${Math.abs(v).toFixed(2)}`;
}

function signedUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : v < 0 ? "-" : "";
  return `${sign}$${Math.abs(v).toFixed(2)}`;
}

function ratio(pnl: number, base: number | null | undefined): number | null {
  return base != null && base > 0 ? pnl / base : null;
}

function signedPct(v: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : v < 0 ? "-" : ""}${(Math.abs(v) * 100).toFixed(2)}%`;
}

function tone(v: number | null): string {
  return v == null || v === 0 ? "" : v > 0 ? "ok" : "bad";
}

export function PortfolioStrip({
  overview,
  execState,
}: {
  overview: OverviewResponse | null;
  execState: ExecResponse | null;
}) {
  const [activeKey, setActiveKey] = useState<string>("ALL");
  const portfolio = overview?.portfolio;
  const strategies = portfolio?.strategies ?? [];
  const total = portfolio?.total ?? {
    bankroll_usd: 0,
    equity_usd: 0,
    realized_usd: 0,
    unrealized_usd: 0,
    today_pnl_usd: 0,
  };
  const netPnl = total.equity_usd - total.bankroll_usd;
  const invested = portfolio?.total.invested_usd;
  const accountReturn = ratio(netPnl, total.bankroll_usd);
  const investedReturn = ratio(netPnl, invested);
  const seriesMap = portfolio?.equity_series ?? execState?.equity_series ?? {};
  const keys = ["ALL", ...strategies.map((s) => s.strategy)];
  const currentSeries =
    seriesMap[activeKey] ??
    (activeKey === "ALL" ? Object.values(seriesMap)[0] ?? [] : []);

  return (
    <section class="ov-card wide desk-portfolio">
      <div class="desk-portfolio-left">
        <div class="section-h-bar">
          <span>PORTFOLIO LEDGER (MARK-TO-MARKET)</span>
          <span class="muted">
            bankroll {usd(total.bankroll_usd)} · net{" "}
            <strong class={netPnl >= 0 ? "ok" : "bad"}>{signedUsd(netPnl)}</strong>
          </span>
        </div>
        <div class="ledger-metrics">
          <div>
            <span class="muted">TOTAL EQUITY</span>
            <strong>{usd(total.equity_usd)}</strong>
          </div>
          <div>
            <span class="muted">REALIZED PNL</span>
            <strong class={total.realized_usd >= 0 ? "ok" : "bad"}>
              {signedUsd(total.realized_usd)}
            </strong>
          </div>
          <div>
            <span class="muted">UNREALIZED MTM</span>
            <strong class={total.unrealized_usd >= 0 ? "ok" : "bad"}>
              {signedUsd(total.unrealized_usd)}
            </strong>
          </div>
          <div>
            <span class="muted">TODAY (UTC)</span>
            <strong class={total.today_pnl_usd >= 0 ? "ok" : "bad"}>
              {signedUsd(total.today_pnl_usd)}
            </strong>
          </div>
        </div>
        <div class="ledger-metrics">
          <div title="Total P&L divided by initial capital">
            <span class="muted">ACCOUNT RETURN</span>
            <strong class={tone(accountReturn)}>{signedPct(accountReturn)}</strong>
            <span class="muted cell-sub">
              {signedUsd(netPnl)} on {usd(total.bankroll_usd)} initial capital
            </span>
          </div>
          <div title="Total P&L divided by the cumulative cost of all buys, including fees">
            <span class="muted">RETURN ON INVESTED CAPITAL</span>
            <strong class={tone(investedReturn)}>{signedPct(investedReturn)}</strong>
            <span class="muted cell-sub">{usd(invested)} cumulative buys</span>
          </div>
        </div>
        {strategies.length > 0 ? (
          <table class="desk-table">
            <thead>
              <tr>
                <th>strategy</th>
                <th>lane</th>
                <th>state</th>
                <th class="num">equity</th>
                <th class="num" title="Account return / return on cumulative invested capital">
                  return / invested
                </th>
                <th class="num">realized</th>
                <th class="num">unreal</th>
                <th class="num">today / lim</th>
              </tr>
            </thead>
            <tbody>
              {strategies.map((s) => (
                <tr
                  key={s.strategy}
                  class={activeKey === s.strategy ? "active" : ""}
                  onClick={() => setActiveKey(s.strategy)}
                >
                  <td>{s.strategy}</td>
                  <td class="muted">{s.lane}</td>
                  <td>
                    <span class={s.halted ? "bad" : s.mode === "live" ? "warn" : "ok"}>
                      {s.halted ? `HALT (${s.halt_reason || "pause"})` : s.mode.toUpperCase()}
                    </span>
                  </td>
                  <td class="num">{usd(s.equity_usd)}</td>
                  <td class="num" title={`Cumulative buys ${usd(s.invested_usd)}`}>
                    {signedPct(ratio(s.equity_usd - s.bankroll_usd, s.bankroll_usd))}
                    <span class="cell-sub muted">
                      {signedPct(ratio(s.equity_usd - s.bankroll_usd, s.invested_usd))}
                    </span>
                  </td>
                  <td class={`num ${s.realized_usd >= 0 ? "ok" : "bad"}`}>
                    {fmtSigned(s.realized_usd, 2)}
                  </td>
                  <td class={`num ${s.unrealized_usd >= 0 ? "ok" : "bad"}`}>
                    {fmtSigned(s.unrealized_usd, 2)}
                  </td>
                  <td class="num">
                    <span class={s.today_pnl_usd >= 0 ? "ok" : "bad"}>
                      {fmtSigned(s.today_pnl_usd, 2)}
                    </span>{" "}
                    <span class="muted">/ -{fmtNum(s.loss_limit, 0)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>

      <div class="desk-portfolio-right">
        <div class="section-h-bar">
          <span>EQUITY CURVE · {activeKey}</span>
          <div class="curve-tabs">
            {keys.map((k) => (
              <button
                key={k}
                type="button"
                class={activeKey === k ? "active" : ""}
                onClick={() => setActiveKey(k)}
              >
                {k === "ALL" ? "ALL" : k.replace(/_paper$/, "")}
              </button>
            ))}
          </div>
        </div>
        <EquityCurve series={currentSeries} width={520} height={116} shadeDrawdown />
      </div>
    </section>
  );
}
