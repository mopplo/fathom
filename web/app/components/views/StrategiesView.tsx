import { useEffect, useState } from "preact/hooks";
import { api, type BacktestRun, type EquityPoint, type StrategyRow } from "../../api";
import { EquityCurve } from "../charts/EquityCurve";
import { EmptyState } from "../EmptyState";

export function StrategiesView() {
  const [rows, setRows] = useState<StrategyRow[]>([]);
  const [runs, setRuns] = useState<BacktestRun[]>([]);
  const [orders, setOrders] = useState<Array<Record<string, unknown>>>([]);
  const [points, setPoints] = useState<EquityPoint[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [openOrder, setOpenOrder] = useState<string>("");
  const [error, setError] = useState<string>("");

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const [strategies, backtests, blotter] = await Promise.all([
          api.strategies(),
          api.backtests(),
          api.orders(),
        ]);
        if (!alive) return;
        setRows(strategies.strategies);
        setRuns(backtests.runs);
        setOrders(blotter.orders);
        setError(strategies.error || backtests.error || blotter.error || "");
        const first = strategies.strategies[0]?.strategy ?? "";
        setSelected(first);
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!selected) return;
    let alive = true;
    void api.equity(selected).then((res) => {
      if (alive) setPoints(res.points);
    });
    return () => {
      alive = false;
    };
  }, [selected]);

  const series = points.map((point) => ({
    t: point.ts,
    equity: Number(point.cash) + Number(point.mtm_value),
  }));

  return (
    <div class="overview">
      <section class="ov-card wide">
        <div class="section-h">STRATEGIES</div>
        {error ? <p class="bad">{error}</p> : null}
        {rows.length === 0 ? (
          <EmptyState title="NO_STRATEGIES" reason={error || "exec_controls is empty"} />
        ) : (
          <table>
            <thead>
              <tr>
                <th>strategy</th>
                <th>mode</th>
                <th>version</th>
                <th>pnl</th>
                <th>excess vs B&amp;H</th>
                <th>samples</th>
                <th>drawdown</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const samplesLeft =
                  row.trades == null ? row.min_samples : Math.max(0, row.min_samples - row.trades);
                const ddPct = row.max_drawdown == null ? null : row.max_drawdown * 100;
                return (
                  <tr
                    key={row.strategy}
                    onClick={() => setSelected(row.strategy)}
                    class={selected === row.strategy ? "active" : ""}
                  >
                    <td>
                      {row.strategy}
                      {row.halted ? <span class="bad"> halt</span> : null}
                    </td>
                    <td>{row.mode}</td>
                    <td class="muted">{row.version || "—"}</td>
                    <td class={row.pnl != null && row.pnl < 0 ? "bad" : "ok"}>
                      {row.pnl == null ? "—" : row.pnl.toFixed(2)}
                    </td>
                    <td
                      class={
                        row.excess_pnl == null
                          ? "muted"
                          : row.excess_pnl >= 0
                            ? "ok"
                            : "bad"
                      }
                    >
                      {row.excess_pnl == null
                        ? "—"
                        : `${row.excess_pnl >= 0 ? "+" : ""}${row.excess_pnl.toFixed(2)}`}
                    </td>
                    <td>{samplesLeft === 0 ? "ready" : `${samplesLeft} short`}</td>
                    <td>
                      {ddPct == null ? "—" : `${ddPct.toFixed(1)}% / ${row.max_drawdown_pct}%`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
      <section class="ov-card wide">
        <div class="section-h">EQUITY {selected}</div>
        <EquityCurve series={series} width={640} height={96} shadeDrawdown />
      </section>
      <section class="ov-card">
        <div class="section-h">BACKTESTS</div>
        {runs.length === 0 ? (
          <EmptyState title="NO_BACKTESTS" reason="Run fathom-backtest after the history migration" />
        ) : (
          <ul class="ov-list">
            {runs.map((run) => (
              <li key={run.id}>
                <div class="q">
                  {run.strategy} · {run.strategy_version || "unversioned"}
                </div>
                <div class="meta">
                  pnl {String(run.report?.pnl ?? "—")} · sharpe {String(run.report?.sharpe ?? "—")} ·
                  dd {String(run.report?.max_drawdown ?? "—")}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section class="ov-card" style={{ gridColumn: "span 2" }}>
        <div class="section-h">BLOTTER · {orders.length}</div>
        {orders.length === 0 ? (
          <EmptyState title="NO_ORDERS" reason="No exec_orders yet" />
        ) : (
          <ul class="ov-list blotter">
            {orders.map((order) => {
              const id = String(order.id);
              const open = openOrder === id;
              const when = String(order.created_at ?? "").replace("T", " ").slice(0, 16);
              return (
                <li key={id} onClick={() => setOpenOrder(open ? "" : id)}>
                  <div class="q">
                    {when} · {String(order.strategy)} {String(order.side)}{" "}
                    {String(order.symbol_or_market)} · {String(order.status)}
                    {order.reject_reason ? ` · ${String(order.reject_reason)}` : ""}
                  </div>
                  <div class="meta">
                    qty {String(order.qty)} · px {String(order.limit_price)} · {String(order.mode)}
                  </div>
                  {open && order.quote_snapshot ? (
                    <pre class="prose">{JSON.stringify(order.quote_snapshot, null, 2)}</pre>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
