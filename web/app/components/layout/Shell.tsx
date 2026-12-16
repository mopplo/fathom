import type { ComponentChildren } from "preact";
import { fmtNum } from "../../lib/edge";
import { binanceConn, loadError, overview, polyConn, status } from "../../store";
import { SystemPulse } from "../SystemPulse";
import { TopBar } from "../TopBar";

function connClass(state: string) {
  if (state === "LIVE") return "ok";
  if (state === "STALE" || state === "RECONNECTING") return "warn";
  return "bad";
}

export function Shell({
  overall,
  lagMs,
  onKeys,
  children,
}: {
  overall: string;
  lagMs: number | null;
  onKeys: () => void;
  children: ComponentChildren;
}) {
  return (
    <div class="board board-v4">
      <TopBar overall={overall} />
      <SystemPulse overview={overview.value} />
      {children}
      <footer class="status">
        <span>
          poly <strong class={connClass(polyConn.value)}>{polyConn.value}</strong>
        </span>
        <span>
          binance <strong class={connClass(binanceConn.value)}>{binanceConn.value}</strong>
        </span>
        <span>
          candidates <strong>{status.value?.candidates ?? "—"}</strong>
        </span>
        <span>
          forecasts <strong>{status.value?.forecasts ?? "—"}</strong>
        </span>
        <span>
          llm $<strong>{fmtNum(status.value?.llm_today?.cost_usd, 4)}</strong>
        </span>
        <span>
          lag <strong>{lagMs == null ? "—" : `${lagMs}ms`}</strong>
        </span>
        {loadError.value ? <span class="bad">{loadError.value}</span> : null}
        <button type="button" onClick={onKeys}>
          ? keys
        </button>
      </footer>
    </div>
  );
}
