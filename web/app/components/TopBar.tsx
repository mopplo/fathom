import { lane, query, type Lane } from "../store";

const LANES: Lane[] = ["OVERVIEW", "PRED", "CRYPTO", "CHAIN", "STRATEGIES"];

export function TopBar({
  execMode,
  feedHealth,
}: {
  execMode: "PAPER" | "LIVE" | "HALTED";
  feedHealth: "OK" | "DEGRADED" | "OFF";
}) {
  const execCls = execMode === "LIVE" ? "warn" : execMode === "HALTED" ? "bad" : "muted";
  const feedCls = feedHealth === "OK" ? "ok" : feedHealth === "DEGRADED" ? "warn" : "bad";

  return (
    <header class="topbar">
      <div class="brand">
        FATHOM<span>.</span>
      </div>
      <div class="topbar-badges" aria-label="execution and feed status">
        <span class={`status-badge badge-${execCls}`}>
          <span class={`dot ${execMode === "LIVE" ? "warn" : execMode === "HALTED" ? "bad" : ""}`} />
          EXEC: {execMode}
        </span>
        <span class={`status-badge badge-${feedCls}`}>
          <span class={`dot ${feedCls}`} />
          FEED: {feedHealth}
        </span>
      </div>
      <nav class="lanes" aria-label="market lanes">
        {LANES.map((l, idx) => (
          <button
            type="button"
            key={l}
            class={lane.value === l ? "active" : ""}
            onClick={() => {
              lane.value = l;
            }}
          >
            {idx} {l}
          </button>
        ))}
      </nav>
      <input
        id="board-search"
        class="search"
        aria-label="Search markets and symbols"
        placeholder="/ search"
        value={query.value}
        onInput={(e) => {
          query.value = (e.target as HTMLInputElement).value;
        }}
      />
    </header>
  );
}
