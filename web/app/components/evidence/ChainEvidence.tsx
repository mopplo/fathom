import type { ChainResponse, OverviewResponse } from "../../api";
import { openMarket, selectedChainKey } from "../../store";
import { EmptyState } from "../EmptyState";

function pct(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const p = v * 100;
  return `${p > 0 ? "+" : ""}${p.toFixed(digits)}%`;
}

export function ChainEvidence({
  overview,
  chain,
}: {
  overview: OverviewResponse | null;
  chain: ChainResponse | null;
}) {
  const rows = overview?.ai_edge?.chain ?? [];
  const liveSignals = (chain?.signals ?? []).slice(0, 3);
  return (
    <section class="ov-card ev-section" id="ev-chain">
      <div class="section-h-bar">
        <span>CHAIN · DO SIGNALS LEAD TO GAINS? (7 DAYS, RESEARCH ONLY)</span>
        <button type="button" class="link-btn" onClick={() => openMarket("CHAIN")}>
          Markets
        </button>
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No CHAIN signals in 7 days" reason={overview?.empty_reasons.CHAIN} />
      ) : (
        <>
          <table class="desk-table">
            <thead>
              <tr>
                <th>signal</th>
                <th class="num">signals</th>
                <th class="num">+1h</th>
                <th class="num">+4h</th>
                <th class="num">+24h</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.kind} onClick={() => openMarket("CHAIN")}>
                  <td>{row.kind}</td>
                  <td class="num">{row.total}</td>
                  {(["1h", "4h", "24h"] as const).map((h) => {
                    const c = row.cells?.[h];
                    if (!c || (c.n === 0 && c.missing === 0)) {
                      return (
                        <td key={h} class="num muted" title="awaiting horizon">
                          wait
                        </td>
                      );
                    }
                    const ci = c.net_median_ci;
                    return (
                      <td
                        key={h}
                        class={`num ${c.n === 0 ? "muted" : c.significant ? "ok" : "muted"}`}
                        title={
                          `n=${c.n} · lost ${c.missing} (${Math.round(c.missing_rate * 100)}%)` +
                          ` · net median ${pct(c.net_median)}` +
                          (ci ? ` [${pct(ci[0])}, ${pct(ci[1])}]` : "") +
                          ` · gross median ${pct(c.median)}` +
                          ` · if lost = -100%: ${pct(c.conservative_net_median)}` +
                          ` · ${c.significant ? "significant after FDR control" : "not significant"}`
                        }
                      >
                        {c.n > 0 ? (
                          <>
                            {pct(c.net_median)}
                            {c.significant ? " *" : ""}
                            <span class="muted cell-sub">
                              {c.net_win_rate != null ? `${Math.round(c.net_win_rate * 100)}% win` : ""}
                              {c.missing > 0 ? ` · ${Math.round(c.missing_rate * 100)}% lost` : ""}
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
          <p class="meta ev-note">
            Median return after a 2% round trip · share of winners · share of pairs we lost track of ·
            * = still significant after correcting for testing many cells at once
          </p>
        </>
      )}
      {liveSignals.length > 0 ? (
        <ul class="ov-list compact">
          {liveSignals.map((s) => (
            <li
              key={String(s.id)}
              onClick={() => {
                selectedChainKey.value = `${s.chain_id}:${s.pair_address}`;
                openMarket("CHAIN");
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
  );
}
