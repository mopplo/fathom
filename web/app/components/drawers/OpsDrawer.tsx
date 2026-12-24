import { useEffect, useState } from "preact/hooks";
import { api, type Heartbeat } from "../../api";
import { fmtNum } from "../../lib/edge";
import { fmtAgeMin, systemVerdict } from "../../lib/verdict";
import { execState, loadError, overview, status } from "../../store";
import { ExecPanel } from "../ExecPanel";

const JOB_LABELS: Record<string, string> = {
  scan: "scan · Polymarket + LLM",
  exec: "exec · strategy runner",
  settle: "settle · score outcomes",
  chain: "chain · DexScreener",
};

function JobRow({ name, hb }: { name: string; hb: Heartbeat }) {
  const dot = hb.health === "off" ? "" : hb.health;
  return (
    <tr>
      <td>
        <span class={`dot ${dot}`} /> {JOB_LABELS[name] ?? name}
      </td>
      <td class="num">{fmtAgeMin(hb.age_min)}</td>
      <td class={hb.health === "bad" ? "bad" : hb.health === "warn" ? "warn" : "muted"}>
        {hb.status ?? "never"}
      </td>
    </tr>
  );
}

export function OpsDrawer({ onRefresh }: { onRefresh: () => void }) {
  const [llmRows, setLlmRows] = useState<Array<Record<string, unknown>>>([]);
  const ov = overview.value;
  const health = systemVerdict(ov?.heartbeats);
  const f = ov?.funnel;

  useEffect(() => {
    let alive = true;
    api
      .llm()
      .then((res) => {
        if (alive) setLlmRows(res.rows as Array<Record<string, unknown>>);
      })
      .catch((e) => {
        loadError.value = e instanceof Error ? e.message : String(e);
      });
    return () => {
      alive = false;
    };
  }, []);

  const errors = Object.entries(ov?.heartbeats ?? {}).filter(([, hb]) => hb.error);

  return (
    <div class="ops">
      <h2>Ops</h2>
      <p class={`verdict-text tone-${health.tone}`}>{health.text}</p>

      <div class="section-h">PIPELINE</div>
      <table>
        <thead>
          <tr>
            <th>job</th>
            <th class="num">last run</th>
            <th>status</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(ov?.heartbeats ?? {}).map(([name, hb]) => (
            <JobRow key={name} name={name} hb={hb} />
          ))}
        </tbody>
      </table>
      {errors.map(([name, hb]) => (
        <pre key={name} class="prose ops-error">
          {name}: {hb.error}
        </pre>
      ))}

      <div class="section-h">TODAY (UTC)</div>
      <div class="kv">
        <span>candidates</span>
        <span>
          {fmtNum(f?.candidates_today, 0)} <span class="muted">/ {fmtNum(f?.candidates_total, 0)} total</span>
        </span>
        <span>forecasts</span>
        <span>
          {fmtNum(f?.forecasts_today, 0)} <span class="muted">/ {fmtNum(f?.forecasts_total, 0)} total</span>
        </span>
        <span>orders</span>
        <span>{fmtNum(f?.orders_today, 0)}</span>
        <span>fills</span>
        <span>{fmtNum(f?.fills_today, 0)}</span>
        <span>chain sig</span>
        <span>{fmtNum(f?.chain_signals_today, 0)}</span>
        <span>llm spend</span>
        <span>
          ${fmtNum(status.value?.llm_today?.cost_usd, 4)}{" "}
          <span class="muted">· {status.value?.llm_today?.calls ?? 0} calls</span>
        </span>
      </div>

      <div class="section-h">LLM SPEND (30D)</div>
      {llmRows.length === 0 ? (
        <div class="muted">No LLM usage recorded</div>
      ) : (
        <table>
          <thead>
            <tr>
              <th>date</th>
              <th class="num">cost</th>
              <th class="num">calls</th>
            </tr>
          </thead>
          <tbody>
            {llmRows.map((row) => (
              <tr key={String(row.usage_date)}>
                <td>{String(row.usage_date)}</td>
                <td class="num">${fmtNum(Number(row.cost_usd), 4)}</td>
                <td class="num">{String(row.calls)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <ExecPanel execState={execState.value} onRefresh={onRefresh} />
    </div>
  );
}
