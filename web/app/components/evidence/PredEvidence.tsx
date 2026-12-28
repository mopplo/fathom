import type { EvidenceResponse, OverviewResponse } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { predVerdict, skillStatusLabel, sourceLabel } from "../../lib/verdict";
import { openMarket, selectedId } from "../../store";
import { ReliabilityChart } from "../charts/ReliabilityChart";
import { SkillChart } from "../charts/SkillChart";

const MIN_CHART_N = 10;

function pct(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

function range(lo: number | null | undefined, hi: number | null | undefined): string | null {
  if (lo == null || hi == null) return null;
  return `${pct(lo)} to ${pct(hi)}`;
}

function NeedMore({ n }: { n: number }) {
  return (
    <div class="empty-inline">
      Need at least {MIN_CHART_N} settled markets (have {n})
    </div>
  );
}

export function PredEvidence({
  overview,
  evidence,
  evidenceError,
  minSamples,
}: {
  overview: OverviewResponse | null;
  evidence: EvidenceResponse | null;
  evidenceError: string | null;
  minSamples: number;
}) {
  const pred = overview?.ai_edge?.pred;
  const verdict = overview ? predVerdict(pred, minSamples) : null;
  const categories = Object.entries(pred?.by_category ?? {}).sort((a, b) => b[1].n - a[1].n);
  const arms = pred?.arms ?? [];
  const div = evidence?.divergence;
  const n = evidence?.n ?? pred?.n ?? 0;

  return (
    <section class="ov-card ev-section" id="ev-pred">
      <div class="section-h-bar">
        <span>PRED · DOES THE AI BEAT THE MARKET PRICE?</span>
        <button type="button" class="link-btn" onClick={() => openMarket("PRED")}>
          Markets
        </button>
      </div>

      <p class="ev-verdict">
        {verdict ? (
          <>
            <span class={`dot ${verdict.tone === "muted" ? "" : verdict.tone}`} /> {verdict.text}
          </>
        ) : (
          "Loading…"
        )}
      </p>

      <div class="evidence-kv ev-kv-4">
        <div>
          <span class="muted">SETTLED</span>
          <strong>
            {pred?.n ?? 0} <span class="muted">/ {minSamples} needed</span>
          </strong>
        </div>
        <div>
          <span class="muted">BRIER · AI vs MARKET (lower wins)</span>
          <strong>
            {fmtNum(pred?.brier_ai, 3)} vs {fmtNum(pred?.brier_market, 3)}
          </strong>
        </div>
        <div>
          <span class="muted">SKILL (95% RANGE)</span>
          <strong class={(pred?.skill ?? 0) > 0 ? "ok" : pred?.skill != null ? "bad" : ""}>
            {pct(pred?.skill)}
          </strong>
          {range(pred?.skill_ci_low, pred?.skill_ci_high) ? (
            <span class="muted cell-sub">{range(pred?.skill_ci_low, pred?.skill_ci_high)}</span>
          ) : null}
        </div>
        <div>
          <span class="muted">TRADING WEIGHT</span>
          <strong>{Math.round((pred?.shrinkage_w ?? 0) * 100)}%</strong>
          <span class="muted cell-sub">share of the AI's view used for sizing</span>
        </div>
      </div>

      {evidenceError ? <p class="bad">{evidenceError}</p> : null}
      <div class="ev-grid-2">
        <div>
          <div class="ev-sub">Calibration · when it says 70%, does it happen 70% of the time?</div>
          {evidence && evidence.n >= MIN_CHART_N ? (
            <ReliabilityChart ai={evidence.reliability.ai} market={evidence.reliability.market} />
          ) : (
            <NeedMore n={n} />
          )}
        </div>
        <div>
          <div class="ev-sub">Skill over time · is the gap closing or widening?</div>
          {evidence && evidence.n >= MIN_CHART_N && evidence.skill_series.length > 0 ? (
            <SkillChart points={evidence.skill_series} />
          ) : (
            <NeedMore n={n} />
          )}
        </div>
      </div>

      <div class="ev-grid-2">
        <div>
          <div class="ev-sub">By category · where is the edge?</div>
          {categories.length === 0 ? (
            <div class="empty-inline">No categorized settlements yet</div>
          ) : (
            <table class="desk-table">
              <thead>
                <tr>
                  <th>category</th>
                  <th class="num">n</th>
                  <th class="num">AI / mkt Brier</th>
                  <th class="num">skill</th>
                  <th>verdict</th>
                </tr>
              </thead>
              <tbody>
                {categories.map(([cat, b]) => {
                  const label = skillStatusLabel(b.status, b.n);
                  return (
                    <tr key={cat}>
                      <td>{cat}</td>
                      <td class="num">{b.n}</td>
                      <td class="num">
                        {fmtNum(b.brier_ai, 3)} / {fmtNum(b.brier_market, 3)}
                      </td>
                      <td class={`num ${(b.skill ?? 0) > 0 ? "ok" : "bad"}`}>{pct(b.skill)}</td>
                      <td>
                        <span class={`stage-chip tone-${label.tone}`}>{label.text}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
        <div>
          <div class="ev-sub">By pricing source · LLM or model?</div>
          {arms.length === 0 ? (
            <div class="empty-inline">No settled forecasts yet</div>
          ) : (
            <>
              <table class="desk-table">
                <thead>
                  <tr>
                    <th>source</th>
                    <th class="num">n</th>
                    <th class="num">skill (95% range)</th>
                    <th>verdict</th>
                  </tr>
                </thead>
                <tbody>
                  {arms.map((arm) => {
                    const label = skillStatusLabel(arm.status, arm.n);
                    const r = range(arm.skill_ci_low, arm.skill_ci_high);
                    return (
                      <tr key={`${arm.prompt_version}|${arm.model}`}>
                        <td title={`${arm.prompt_version} · ${arm.model}`}>
                          {sourceLabel(arm.prompt_version)}
                          {arm.active ? <span class="muted"> · trading</span> : null}
                          <span class="cell-sub muted">
                            {arm.prompt_version} · {(arm.models ?? [arm.model]).join(", ")}
                          </span>
                        </td>
                        <td class="num">{arm.n}</td>
                        <td class={`num ${(arm.skill_ci_low ?? -1) > 0 ? "ok" : "muted"}`}>
                          {pct(arm.skill)}
                          {r ? <span class="cell-sub">{r}</span> : null}
                        </td>
                        <td>
                          <span class={`stage-chip tone-${label.tone}`}>{label.text}</span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p class="meta ev-note">
                The blind LLM never sees the market price. If it does no worse than the one that does,
                the model is copying the price, not adding information.
              </p>
            </>
          )}
        </div>
      </div>

      <div class="ev-shadow">
        <div class="ev-sub">Hypothetical YES trades · research only, after costs</div>
        {(evidence?.shadow_arms ?? []).length === 0 ? (
          <div class="empty-inline">No settled forecasts yet</div>
        ) : (
          <div class="table-scroll">
            <table class="desk-table">
              <thead>
                <tr>
                  <th>source</th>
                  <th class="num">trades</th>
                  <th class="num">total P&amp;L</th>
                  <th class="num">total return</th>
                  <th class="num">average / trade</th>
                  <th class="num">95% range</th>
                </tr>
              </thead>
              <tbody>
                {[...(evidence?.shadow_arms ?? [])]
                  .sort((a, b) => Number(b.active) - Number(a.active))
                  .map((s) => (
                    <tr key={`${s.prompt_version}|${s.model}`}>
                      <td title={s.model}>
                        {sourceLabel(s.prompt_version)}
                        <span class="cell-sub muted">
                          {s.prompt_version} · {s.model}
                        </span>
                      </td>
                      <td class="num">{s.n}</td>
                      <td class={`num ${s.pnl_usd > 0 ? "ok" : s.pnl_usd < 0 ? "bad" : ""}`}>
                        {fmtSigned(s.pnl_usd, 2)}
                      </td>
                      <td class="num">{pct(s.total_return)}</td>
                      <td class="num">{pct(s.mean_return)}</td>
                      <td class="num">{range(s.ci_low, s.ci_high) ?? "—"}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}
        <p class="meta ev-note">
          Earliest settled forecast per market and version. Buys YES with $10 when the AI is at least 8
          points above the market after half the spread and the market's Polymarket taker fee
          (1.5 percentage points when the spread is missing).
          These trades are never placed as orders.
        </p>
      </div>

      <div class="ev-grid-2">
        <div>
          <div class="ev-sub">
            Big disagreements · AI and market {div ? `${Math.round(div.threshold * 100)}+` : "10+"} points apart
          </div>
          {!div || div.n === 0 ? (
            <div class="empty-inline">No settled forecasts that far from the market yet</div>
          ) : (
            <div class="evidence-kv">
              <div>
                <span class="muted">MARKETS</span>
                <strong>{div.n}</strong>
              </div>
              <div>
                <span class="muted">AI / MKT BRIER</span>
                <strong>
                  {fmtNum(div.brier_ai, 3)} / {fmtNum(div.brier_market, 3)}
                </strong>
              </div>
              <div>
                <span class="muted">SKILL (95% RANGE)</span>
                <strong class={(div.skill ?? 0) > 0 ? "ok" : "bad"}>{pct(div.skill)}</strong>
                {range(div.ci_low, div.ci_high) ? (
                  <span class="muted cell-sub">{range(div.ci_low, div.ci_high)}</span>
                ) : null}
              </div>
              <div>
                <span class="muted">WHY IT MATTERS</span>
                <span class="cell-sub">These are the only forecasts that would trigger a trade.</span>
              </div>
            </div>
          )}
        </div>
        <div>
          <div class="ev-sub">Would trade now · after shrinkage and market fees</div>
          {(pred?.top_positive ?? []).length === 0 ? (
            <div class="empty-inline">No market clears the cost after shrinkage</div>
          ) : (
            <ul class="ov-list compact">
              {(pred?.top_positive ?? []).map((item) => (
                <li
                  key={item.market_id}
                  onClick={() => {
                    selectedId.value = item.market_id;
                    openMarket("PRED");
                  }}
                >
                  <div class="q">{item.question}</div>
                  <div class="meta">
                    {item.side} · AI {fmtNum(item.p_cal, 2)} vs market {fmtNum(item.m, 2)} · net{" "}
                    <span class="ok">{fmtSigned(item.net_edge, 3)}</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
