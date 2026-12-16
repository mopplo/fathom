import { lane, query, type Lane } from "../store";

function connClass(s: string) {
  if (s === "LIVE") return "ok";
  if (s === "STALE" || s === "RECONNECTING") return "warn";
  return "bad";
}

const LANES: Lane[] = ["OVERVIEW", "PRED", "CRYPTO", "CHAIN", "STRATEGIES"];

export function TopBar({ overall }: { overall: string }) {
  return (
    <header class="topbar">
      <div class="brand">
        FATHOM<span>.</span>
      </div>
      <div class="live">
        <span class={`dot ${connClass(overall)}`} />
        {overall}
      </div>
      <div class="lanes">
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
      </div>
      <input
        id="board-search"
        class="search"
        placeholder="/ search"
        value={query.value}
        onInput={(e) => {
          query.value = (e.target as HTMLInputElement).value;
        }}
      />
    </header>
  );
}
