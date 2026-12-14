import { api, type ExecResponse } from "../api";
import { fmtNum, fmtSigned } from "../lib/edge";
import { fillToken } from "../store";
import { EquityCurve } from "./charts/EquityCurve";

export function ExecPanel({
  execState,
  onRefresh,
}: {
  execState: ExecResponse | null;
  onRefresh: () => void;
}) {
  async function ctrl(action: string, strategy?: string) {
    const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
    if (!token) return;
    await api.controls({ action, strategy }, token);
    onRefresh();
  }

  const controls = execState?.controls ?? [];
  const firstSeries = Object.values(execState?.equity_series ?? {})[0] ?? [];

  return (
    <div class="exec-panel">
      <div class="section-h">EXEC CONTROLS</div>
      <div class="exec-actions">
        <button type="button" onClick={() => void ctrl("kill")}>
          kill all
        </button>
      </div>
      {controls.map((c) => {
        const strategy = String(c.strategy);
        const pnl = execState?.today_pnl_by_strategy?.[strategy] ?? 0;
        const limit = Number(c.daily_loss_limit_usd) || 1;
        const room = limit + pnl;
        const pct = Math.max(0, Math.min(100, (room / limit) * 100));
        return (
          <div key={strategy} class="exec-card">
            <div>
              <strong>{strategy}</strong> · {String(c.lane)} ·{" "}
              <span class={c.halted ? "bad" : "ok"}>{c.halted ? "HALTED" : String(c.mode)}</span>
            </div>
            <div class="meta">
              pnl {fmtSigned(pnl)} / limit {fmtNum(limit, 0)} · room {fmtNum(room, 2)}
            </div>
            <div class="loss-bar">
              <span style={{ width: `${pct}%` }} />
            </div>
            <div class="exec-actions">
              <button type="button" onClick={() => void ctrl("pause", strategy)}>
                pause
              </button>
              <button type="button" onClick={() => void ctrl("resume", strategy)}>
                resume
              </button>
            </div>
          </div>
        );
      })}
      <div class="section-h" style={{ marginTop: "0.75rem" }}>
        POSITIONS
      </div>
      {(execState?.positions ?? []).length === 0 ? (
        <div class="muted">flat</div>
      ) : (
        (execState?.positions ?? []).map((p) => (
          <div key={`${p.strategy}:${p.symbol_or_market}:${p.mode}`} class="meta">
            {String(p.symbol_or_market)} · {String(p.side)} · qty {fmtNum(Number(p.qty), 6)} @{" "}
            {fmtNum(Number(p.avg_price), 4)} · realized {fmtNum(Number(p.realized_pnl_usd), 2)}
          </div>
        ))
      )}
      <div class="section-h" style={{ marginTop: "0.75rem" }}>
        EQUITY
      </div>
      <EquityCurve series={firstSeries} width={240} height={56} />
    </div>
  );
}
