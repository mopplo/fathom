import { systemVerdict } from "../lib/verdict";
import { marketsSub, openMarket, overview, query, tab, type Tab } from "../store";

const TABS: Array<[Tab, string]> = [
  ["TODAY", "Today"],
  ["MARKETS", "Markets"],
  ["EVIDENCE", "Evidence"],
  ["LEDGER", "Ledger"],
];

export function TopBar({
  execMode,
  onOps,
}: {
  execMode: "PAPER" | "LIVE" | "HALTED";
  onOps: () => void;
}) {
  const execCls = execMode === "LIVE" ? "warn" : execMode === "HALTED" ? "bad" : "muted";
  const health = systemVerdict(overview.value?.heartbeats);

  return (
    <header class="topbar">
      <div class="brand">
        FATHOM<span>.</span>
      </div>
      <nav class="lanes" aria-label="pages">
        {TABS.map(([t, label], idx) => (
          <button
            type="button"
            key={t}
            class={tab.value === t ? "active" : ""}
            aria-current={tab.value === t ? "page" : undefined}
            onClick={() => {
              tab.value = t;
            }}
          >
            <kbd>{idx + 1}</kbd> {label}
          </button>
        ))}
      </nav>
      <input
        id="board-search"
        class="search"
        aria-label="Search markets"
        placeholder="/ search markets"
        value={query.value}
        onFocus={() => {
          if (tab.value !== "MARKETS") openMarket(marketsSub.value);
        }}
        onInput={(e) => {
          query.value = (e.target as HTMLInputElement).value;
        }}
      />
      <button
        type="button"
        class={`health-btn tone-${health.tone}`}
        title={`${health.text} · press o for ops`}
        aria-label={`System: ${health.text}. Open ops panel`}
        onClick={onOps}
      >
        <span class={`dot ${health.tone === "muted" ? "" : health.tone}`} />
        {health.short}
      </button>
      <span class={`status-badge badge-${execCls}`} title="Execution mode">
        {execMode}
      </span>
    </header>
  );
}
