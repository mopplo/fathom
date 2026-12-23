import type { ComponentChildren } from "preact";
import { fmtNum } from "../../lib/edge";
import { binanceConn, execState, loadError, overview, polyConn, status } from "../../store";
import { SystemPulse } from "../SystemPulse";
import { TopBar } from "../TopBar";

function connClass(state: string) {
  if (state === "LIVE") return "ok";
  if (state === "STALE" || state === "RECONNECTING") return "warn";
  return "bad";
}

export function Shell({
  lagMs,
  onKeys,
  children,
}: {
  lagMs: number | null;
  onKeys: () => void;
  children: ComponentChildren;
}) {
  const controls = execState.value?.controls ?? [];
  const anyLive = controls.some((c) => String(c.mode) === "live" && !c.halted);
  const allHalted = controls.length > 0 && controls.every((c) => Boolean(c.halted));
  const execMode: "PAPER" | "LIVE" | "HALTED" = anyLive
    ? "LIVE"
    : allHalted
      ? "HALTED"
      : "PAPER";

  const wsOk = binanceConn.value === "LIVE" || polyConn.value === "LIVE";
  const wsConnecting =
    binanceConn.value === "RECONNECTING" ||
    polyConn.value === "RECONNECTING" ||
    binanceConn.value === "STALE" ||
    polyConn.value === "STALE";
  const feedHealth: "OK" | "DEGRADED" | "OFF" = wsOk
    ? "OK"
    : wsConnecting || overview.value != null
      ? "DEGRADED"
      : "OFF";

  return (
    <div class="board board-v4">
      <TopBar execMode={execMode} feedHealth={feedHealth} />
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
