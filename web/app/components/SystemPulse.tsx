import type { OverviewResponse } from "../api";
import { fmtNum } from "../lib/edge";

function Heart({
  label,
  hb,
}: {
  label: string;
  hb: OverviewResponse["heartbeats"]["scan"] | undefined;
}) {
  const health = hb?.health ?? "off";
  const age =
    hb?.age_min == null ? "—" : hb.age_min < 1 ? "<1m" : `${hb.age_min.toFixed(0)}m`;
  return (
    <span class={`pulse-chip health-${health}`} title={hb?.error || hb?.status || ""}>
      <span class={`dot ${health === "ok" ? "ok" : health === "warn" ? "warn" : health === "bad" ? "bad" : ""}`} />
      {label} <strong>{age}</strong>
    </span>
  );
}

export function SystemPulse({ overview }: { overview: OverviewResponse | null }) {
  const f = overview?.funnel;
  if (!overview) {
    return (
      <div class="system-pulse">
        <span class="pulse-chip">pipeline loading…</span>
      </div>
    );
  }
  return (
    <div class="system-pulse">
      <Heart label="scan" hb={overview.heartbeats.scan} />
      <Heart label="exec" hb={overview.heartbeats.exec} />
      <Heart label="settle" hb={overview.heartbeats.settle} />
      <Heart label="chain" hb={overview.heartbeats.chain} />
      <span class="pulse-sep">│</span>
      <span class="pulse-chip">
        cand <strong>{fmtNum(f?.candidates_today, 0)}</strong>
      </span>
      <span class="pulse-chip">
        fcst <strong>{fmtNum(f?.forecasts_today, 0)}</strong>
      </span>
      <span class="pulse-chip">
        ord <strong>{fmtNum(f?.orders_today, 0)}</strong>
      </span>
      <span class="pulse-chip">
        fill <strong>{fmtNum(f?.fills_today, 0)}</strong>
      </span>
      <span class="pulse-chip">
        chainΣ <strong>{fmtNum(f?.chain_signals_today, 0)}</strong>
      </span>
    </div>
  );
}
