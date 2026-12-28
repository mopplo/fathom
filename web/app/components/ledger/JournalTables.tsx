import { useEffect, useState } from "preact/hooks";
import { api } from "../../api";
import { fmtNum } from "../../lib/edge";
import { EmptyState } from "../EmptyState";

type Row = Record<string, unknown>;

/** Manual PRED decisions and logged trades, newest first. */
export function JournalTables() {
  const [journal, setJournal] = useState<{ decisions: unknown[]; trades: unknown[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .journal()
      .then((res) => {
        if (alive) setJournal(res);
      })
      .catch((e) => {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
  }, []);

  if (error) return <p class="bad">{error}</p>;
  if (!journal) return <EmptyState title="Loading…" />;

  const decisions = journal.decisions as Row[];
  const trades = journal.trades as Row[];
  return (
    <div class="journal">
      <div>
        <div class="ev-sub">Decisions</div>
        {decisions.length === 0 ? (
          <EmptyState title="No decisions yet" />
        ) : (
          <table class="desk-table">
            <thead>
              <tr>
                <th>id</th>
                <th>market</th>
                <th>action</th>
                <th>risk</th>
              </tr>
            </thead>
            <tbody>
              {decisions.map((row) => (
                <tr key={String(row.id)}>
                  <td class="muted">{String(row.id)}</td>
                  <td class="reason">{String(row.market_id ?? "—")}</td>
                  <td>{String(row.action)}</td>
                  <td class={row.risk_allow ? "ok" : "bad"}>
                    {row.risk_allow ? "allow" : "deny"}
                    {row.risk_reason ? <span class="muted"> · {String(row.risk_reason)}</span> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div>
        <div class="ev-sub">Logged trades</div>
        {trades.length === 0 ? (
          <EmptyState title="No trades logged" reason="Use Log fill after a manual Polymarket trade" />
        ) : (
          <table class="desk-table">
            <thead>
              <tr>
                <th>market</th>
                <th>side</th>
                <th>settled</th>
                <th class="num">pnl</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((row) => (
                <tr key={String(row.id)}>
                  <td class="reason">{String(row.market_id)}</td>
                  <td>{String(row.side)}</td>
                  <td>{row.settled ? "yes" : "no"}</td>
                  <td class="num">{row.pnl_usd == null ? "—" : fmtNum(Number(row.pnl_usd), 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
