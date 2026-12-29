import { useState } from "preact/hooks";
import type { PromotionRow } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import {
  fmtReturn,
  moneyVerdict,
  orderReason,
  predVerdict,
  strategyStage,
  systemVerdict,
  type Stage,
  type Tone,
} from "../../lib/verdict";
import { cryptoQuotes, drawer, openMarket, overview, selectedId, tab } from "../../store";
import { ActionAlerts } from "../desk/ActionAlerts";
import { EquityCurve } from "../charts/EquityCurve";
import { EmptyState } from "../EmptyState";
import { MarkTime } from "../ledger/MarkTime";

const PRED_GATE_STRATEGY = "pred_edge_paper";
const DEFAULT_PRED_MIN_SAMPLES = 100;

export function jumpToEvidence(lane: string) {
  tab.value = "EVIDENCE";
  window.setTimeout(() => {
    document.getElementById(`ev-${lane.toLowerCase()}`)?.scrollIntoView({ block: "start" });
  }, 0);
}

function VerdictLine({
  label,
  tone,
  text,
  action,
  onAction,
}: {
  label: string;
  tone: Tone;
  text: string;
  action: string;
  onAction: () => void;
}) {
  const split = text.indexOf(" — ");
  return (
    <div class="verdict-row">
      <span class="verdict-label">{label}</span>
      <span class={`dot ${tone === "muted" ? "" : tone}`} />
      <span class="verdict-text">
        {split > 0 ? (
          <>
            <strong class={`tone-${tone}`}>{text.slice(0, split)}</strong>
            {text.slice(split)}
          </>
        ) : (
          text
        )}
      </span>
      <button type="button" class="link-btn" onClick={onAction}>
        {action}
      </button>
    </div>
  );
}

function StageChip({ stage }: { stage: Stage }) {
  return <span class={`stage-chip tone-${stage.tone}`}>{stage.stage}</span>;
}

function SampleBar({ samples, min }: { samples: number; min: number }) {
  const pct = min > 0 ? Math.min(100, (samples / min) * 100) : 0;
  return (
    <span class="sample-bar" title={`${samples} of ${min} samples needed`}>
      <span class="sample-track">
        <span style={{ width: `${pct}%` }} />
      </span>
      <span class="num">
        {samples}/{min}
      </span>
    </span>
  );
}

export function TodayPage() {
  const [showIdle, setShowIdle] = useState(false);
  const ov = overview.value;
  const promotions = ov?.promotion ?? [];
  const positions = (ov?.open_positions ?? []).filter((p) => !p.dust);
  const dust = (ov?.open_positions ?? []).filter((p) => p.dust);
  const minSamples =
    promotions.find((p) => p.strategy === PRED_GATE_STRATEGY)?.min_samples ?? DEFAULT_PRED_MIN_SAMPLES;

  const edge = ov ? predVerdict(ov.ai_edge?.pred, minSamples) : { tone: "muted" as Tone, text: "Loading…" };
  const money = ov
    ? moneyVerdict(ov.portfolio?.total, positions.length)
    : { tone: "muted" as Tone, text: "Loading…" };
  const system = systemVerdict(ov?.heartbeats);

  const pnlByStrategy = new Map(
    (ov?.portfolio?.strategies ?? []).map((s) => [s.strategy, s.realized_usd + s.unrealized_usd]),
  );
  const portfolioByStrategy = new Map((ov?.portfolio?.strategies ?? []).map((s) => [s.strategy, s]));
  const staged = promotions.map((row) => ({ row, stage: strategyStage(row) }));
  const active = staged.filter((s) => s.stage.stage !== "Idle");
  const idle = staged.filter((s) => s.stage.stage === "Idle");

  // The verdict lines already carry the calibration gate and job health.
  const alerts = (ov?.alerts ?? []).filter(
    (a) => a.id !== "pred:calibration_gate" && !a.id.startsWith("job:"),
  );
  const fills = (ov?.recent_orders ?? [])
    .filter((o) => o.status === "filled" || o.status === "partial")
    .slice(0, 5);

  const strategyRow = ({ row, stage }: { row: PromotionRow; stage: Stage }) => {
    const pnl = pnlByStrategy.get(row.strategy);
    const pf = portfolioByStrategy.get(row.strategy);
    return (
      <tr key={row.strategy} onClick={() => jumpToEvidence(row.lane)}>
        <td>
          {row.strategy.replace(/_paper$/, "")}
          {row.strategy === "cex_ma_paper" ? <span class="cell-sub muted">exit only</span> : null}
        </td>
        <td class="muted">{row.lane}</td>
        <td>
          <StageChip stage={stage} />
        </td>
        <td class="reason">{stage.reason}</td>
        <td>
          <SampleBar samples={row.samples} min={row.min_samples} />
          <span class="cell-sub muted">
            {row.lane === "CRYPTO" ? "backtest" : row.lane === "PRED" ? "settled forecasts" : ""}
          </span>
        </td>
        <td class={`num ${pnl == null || pnl === 0 ? "muted" : pnl > 0 ? "ok" : "bad"}`}>
          {pnl == null ? "—" : fmtSigned(pnl, 2)}
          {pf && pf.bankroll_usd > 0 ? (
            <span class="cell-sub muted">{fmtReturn(pf.equity_usd - pf.bankroll_usd, pf.bankroll_usd)}</span>
          ) : null}
        </td>
      </tr>
    );
  };

  return (
    <div class="today">
      <ActionAlerts alerts={alerts} />

      <section class="ov-card verdicts" aria-label="today at a glance">
        <VerdictLine
          label="Edge"
          tone={edge.tone}
          text={edge.text}
          action="Evidence"
          onAction={() => jumpToEvidence("PRED")}
        />
        <VerdictLine
          label="Money"
          tone={money.tone}
          text={money.text}
          action="Ledger"
          onAction={() => (tab.value = "LEDGER")}
        />
        <VerdictLine
          label="System"
          tone={system.tone}
          text={system.text}
          action="Ops"
          onAction={() => (drawer.value = "ops")}
        />
      </section>

      <section class="ov-card trend-status">
        <div class="section-h-bar">
          <span>TREND PAPER</span>
          <span class="muted">equity since this paper epoch, against BTC buy and hold</span>
        </div>
        {!ov ? (
          <EmptyState title="Loading…" />
        ) : (
          <>
            <div class="trend-charts">
              <div>
                <div class="meta">Equity and BTC buy and hold</div>
                <EquityCurve
                  series={ov.trend?.equity ?? []}
                  compare={ov.trend?.btc_hold}
                  shadeDrawdown
                  empty="No equity marks since this paper epoch"
                />
              </div>
              <div>
                <div class="meta">Drawdown from the epoch peak</div>
                <EquityCurve
                  series={ov.trend?.drawdown ?? []}
                  unit="pct"
                  empty="No drawdown yet"
                />
              </div>
            </div>
            <dl class="trend-facts">
              <div>
                <dt>Last run</dt>
                <dd>{ov.trend?.last_result ?? "—"}</dd>
              </div>
              <div>
                <dt>Why no trade</dt>
                <dd>{ov.trend?.no_trade_reason || "Last run traded"}</dd>
              </div>
              <div>
                <dt>Next run</dt>
                <dd>{ov.trend?.next_run_at ? ov.trend.next_run_at.replace("T", " ").replace(".000Z", " UTC") : "—"}</dd>
              </div>
              <div>
                <dt>Halt room</dt>
                <dd>
                  {ov.trend ? `${(ov.trend.halt_room * 100).toFixed(1)}% before the 20% stop` : "—"}
                </dd>
              </div>
              <div>
                <dt>Daily loss room</dt>
                <dd>{ov.trend ? `$${ov.trend.daily_loss_room.toFixed(2)} left today` : "—"}</dd>
              </div>
            </dl>
          </>
        )}
      </section>

      <section class="ov-card">
        <div class="section-h-bar">
          <span>STRATEGIES</span>
          <span class="muted">what each strategy has proven so far</span>
        </div>
        {promotions.length === 0 ? (
          <EmptyState
            title={ov ? "No strategies configured" : "Loading…"}
            reason={ov ? "Add rows to exec_controls to track strategies" : undefined}
          />
        ) : (
          <table class="desk-table strategy-table">
            <thead>
              <tr>
                <th>strategy</th>
                <th>lane</th>
                <th>stage</th>
                <th>why</th>
                <th>samples</th>
                <th class="num">paper pnl / return</th>
              </tr>
            </thead>
            <tbody>
              {active.map(strategyRow)}
              {showIdle ? idle.map(strategyRow) : null}
              {idle.length > 0 ? (
                <tr class="fold-row" onClick={() => setShowIdle(!showIdle)}>
                  <td colSpan={6} class="muted">
                    {showIdle
                      ? "Hide idle strategies"
                      : `${idle.length} idle ${idle.length === 1 ? "strategy" : "strategies"} · show`}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        )}
      </section>

      <div class="today-split">
        <section class="ov-card">
          <div class="section-h-bar">
            <span>OPEN POSITIONS ({positions.length})</span>
            {positions.length > 5 ? (
              <button type="button" class="link-btn" onClick={() => (tab.value = "LEDGER")}>
                All in Ledger
              </button>
            ) : null}
          </div>
          {!ov ? (
            <EmptyState title="Loading…" />
          ) : positions.length === 0 && dust.length === 0 ? (
            <EmptyState title="No open positions" reason="Capital stays in cash until a strategy fires" />
          ) : positions.length === 0 ? (
            <EmptyState title="No open positions" reason="Only unsellable dust remains" />
          ) : (
            <table class="desk-table">
              <thead>
                <tr>
                  <th>instrument</th>
                  <th>side</th>
                  <th class="num">unreal</th>
                  <th class="num">age</th>
                </tr>
              </thead>
              <tbody>
                {positions.slice(0, 5).map((p) => {
                  const wsPx = p.lane === "CRYPTO" ? cryptoQuotes.value[p.symbol_or_market]?.last : null;
                  const mark = wsPx != null && Number.isFinite(wsPx) ? wsPx : p.mark_price;
                  const unreal = (mark - p.avg_price) * p.qty;
                  return (
                    <tr
                      key={`${p.strategy}:${p.symbol_or_market}:${p.side}`}
                      onClick={() => {
                        if (p.lane === "PRED") selectedId.value = p.symbol_or_market;
                        openMarket(p.lane === "PRED" ? "PRED" : "CRYPTO");
                      }}
                    >
                      <td>
                        <div class="pos-title">{p.title}</div>
                        <div class="meta">{p.strategy.replace(/_paper$/, "")}</div>
                        <MarkTime position={p} />
                      </td>
                      <td>{p.side.toUpperCase()}</td>
                      <td class={`num ${unreal >= 0 ? "ok" : "bad"}`}>{fmtSigned(unreal, 2)}</td>
                      <td class="num muted">
                        {p.age_hours == null
                          ? "—"
                          : p.age_hours < 24
                            ? `${p.age_hours.toFixed(0)}h`
                            : `${(p.age_hours / 24).toFixed(1)}d`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          {dust.length > 0 ? (
            <ul class="dust-list">
              {dust.map((p) => (
                <li key={`${p.strategy}:${p.symbol_or_market}`}>
                  <span class="dust-tag">零头</span> {p.symbol_or_market} · qty {fmtNum(p.qty, 6)} · not counted as open
                </li>
              ))}
            </ul>
          ) : null}
        </section>

        <section class="ov-card">
          <div class="section-h-bar">
            <span>RECENT FILLS</span>
            <button type="button" class="link-btn" onClick={() => (tab.value = "LEDGER")}>
              All orders
            </button>
          </div>
          {!ov ? (
            <EmptyState title="Loading…" />
          ) : fills.length === 0 ? (
            <EmptyState title="No recent fills" reason="Rejected and pending orders are in the Ledger" />
          ) : (
            <ul class="ov-list compact">
              {fills.map((o) => (
                <li key={String(o.id)} onClick={() => (tab.value = "LEDGER")}>
                  <div class="blotter-line">
                    <span class="blotter-main">
                      <strong>{String(o.strategy).replace(/_paper$/, "")}</strong> ·{" "}
                      {String(o.title || o.symbol_or_market || "")}
                    </span>
                    <span class="blotter-tags">
                      <span class="muted">{String(o.side)}</span>
                      <span class="num">
                        {(() => {
                          const price = Number(o.fill_price ?? o.limit_price);
                          return fmtNum(price, price >= 100 ? 2 : 3);
                        })()}
                      </span>
                    </span>
                  </div>
                  <div class="meta">{orderReason(o)}</div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
