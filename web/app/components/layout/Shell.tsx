import type { ComponentChildren } from "preact";
import { binanceConn, execState, loadError, polyConn } from "../../store";
import { TopBar } from "../TopBar";

function connClass(state: string) {
  if (state === "LIVE") return "ok";
  if (state === "STALE" || state === "RECONNECTING") return "warn";
  return "bad";
}

export function Shell({
  lagMs,
  onKeys,
  onOps,
  children,
}: {
  lagMs: number | null;
  onKeys: () => void;
  onOps: () => void;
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

  return (
    <div class="board">
      <TopBar execMode={execMode} onOps={onOps} />
      {children}
      <footer class="status">
        <span>
          poly <strong class={connClass(polyConn.value)}>{polyConn.value}</strong>
        </span>
        <span>
          binance <strong class={connClass(binanceConn.value)}>{binanceConn.value}</strong>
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
