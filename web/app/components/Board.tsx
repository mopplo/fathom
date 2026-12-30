import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import {
  boardItems,
  chain,
  commandOpen,
  crypto,
  drawer,
  execState,
  filteredItems,
  loadError,
  marketsSub,
  openFill,
  openMarket,
  overview,
  selectedChainKey,
  selectedId,
  selectedItem,
  status,
  tab,
  type Tab,
} from "../store";
import { connectBinance } from "../ws/binance";
import { connectPolymarket, type PolyClient } from "../ws/polymarket";
import { CommandPalette } from "./CommandPalette";
import { FillDrawer } from "./drawers/FillDrawer";
import { JournalDrawer } from "./drawers/JournalDrawer";
import { KeysDrawer } from "./drawers/KeysDrawer";
import { OpsDrawer } from "./drawers/OpsDrawer";
import { Shell } from "./layout/Shell";
import { EvidencePage } from "./pages/EvidencePage";
import { LedgerPage } from "./pages/LedgerPage";
import { MarketsPage } from "./pages/MarketsPage";
import { TodayPage } from "./pages/TodayPage";

const TAB_KEYS: Record<string, Tab> = { "1": "TODAY", "2": "MARKETS", "3": "EVIDENCE", "4": "LEDGER" };
/** Matches the server cache, so a visible tab does not query Supabase more often than that. */
const POLL_MS = 300_000;

export function Board() {
  const [, setTick] = useState(0);
  const refreshedAt = useRef<number | null>(null);
  const polyRef = useRef<PolyClient | null>(null);

  async function refresh() {
    // Overview/status first so the health light fills before the heavier board payload.
    const [o, s, e] = await Promise.all([
      api.overview().catch(() => null),
      api.status(),
      api.exec().catch(() => null),
    ]);
    if (o) overview.value = o;
    status.value = s;
    if (e) execState.value = e;
    loadError.value = s.error;

    // Market lists are only shown on those tabs; the Today page does not need them.
    if (tab.value === "MARKETS" || tab.value === "EVIDENCE") await refreshMarkets();
    refreshedAt.current = Date.now();
  }

  async function refreshMarkets() {
    const [b, c, ch] = await Promise.all([
      api.board(),
      api.crypto(),
      api.chain().catch(() => null),
    ]);
    boardItems.value = b.items;
    crypto.value = c;
    if (ch) chain.value = ch;
    if (!selectedId.value && b.items[0]) selectedId.value = b.items[0].market_id;
    if (!selectedChainKey.value && ch?.pairs?.[0]) {
      selectedChainKey.value = `${ch.pairs[0].chain_id}:${ch.pairs[0].pair_address}`;
    }
    const ids = b.items.map((i) => i.yes_token_id).filter(Boolean) as string[];
    polyRef.current?.setAssets(ids);
  }

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        if (!alive || document.hidden) return;
        await refresh();
      } catch (e) {
        if (alive) loadError.value = e instanceof Error ? e.message : String(e);
      }
    };
    const onVisible = () => {
      if (!document.hidden) void load();
    };
    void load();
    const poll = window.setInterval(load, POLL_MS);
    const flash = window.setInterval(() => setTick((n) => n + 1), 250);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      window.clearInterval(poll);
      window.clearInterval(flash);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const currentTab = tab.value;
  useEffect(() => {
    if (currentTab !== "MARKETS" && currentTab !== "EVIDENCE") return;
    if (boardItems.value.length > 0 && chain.value) return;
    void refreshMarkets().catch((e) => {
      loadError.value = e instanceof Error ? e.message : String(e);
    });
  }, [currentTab]);

  useEffect(() => {
    const poly = connectPolymarket();
    const bin = connectBinance();
    polyRef.current = poly;
    return () => {
      poly.stop();
      bin.stop();
    };
  }, []);

  useEffect(() => {
    let gPending = false;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "Escape") {
        drawer.value = null;
        commandOpen.value = false;
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        commandOpen.value = !commandOpen.value;
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (TAB_KEYS[e.key]) tab.value = TAB_KEYS[e.key];
      if (e.key === "/") {
        e.preventDefault();
        openMarket(marketsSub.value);
        window.setTimeout(() => document.getElementById("board-search")?.focus(), 0);
      }
      if (e.key === "?") drawer.value = "keys";
      if (e.key === "o") drawer.value = "ops";
      if (e.key === "f") openFill();
      if (gPending) {
        if (e.key === "j") drawer.value = "journal";
        gPending = false;
        return;
      }
      if (e.key === "g") {
        gPending = true;
        window.setTimeout(() => {
          gPending = false;
        }, 600);
        return;
      }
      if ((e.key === "j" || e.key === "k") && tab.value === "MARKETS" && marketsSub.value === "PRED") {
        const items = filteredItems.value;
        if (!items.length) return;
        const idx = Math.max(
          0,
          items.findIndex((i) => i.market_id === selectedItem.value?.market_id),
        );
        const next = e.key === "j" ? Math.min(items.length - 1, idx + 1) : Math.max(0, idx - 1);
        selectedId.value = items[next].market_id;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const lagMs = refreshedAt.current == null ? null : Date.now() - refreshedAt.current;

  return (
    <Shell lagMs={lagMs} onKeys={() => (drawer.value = "keys")} onOps={() => (drawer.value = "ops")}>
      {tab.value === "TODAY" ? (
        <div class="page">
          <TodayPage />
        </div>
      ) : null}
      {tab.value === "MARKETS" ? <MarketsPage /> : null}
      {tab.value === "EVIDENCE" ? (
        <div class="page">
          <EvidencePage />
        </div>
      ) : null}
      {tab.value === "LEDGER" ? (
        <div class="page">
          <LedgerPage />
        </div>
      ) : null}

      {drawer.value ? (
        <div class="drawer-backdrop" onClick={() => (drawer.value = null)}>
          <div class="drawer" onClick={(e) => e.stopPropagation()}>
            {drawer.value === "ops" ? <OpsDrawer onRefresh={() => void refresh()} /> : null}
            {drawer.value === "keys" ? <KeysDrawer /> : null}
            {drawer.value === "journal" ? <JournalDrawer /> : null}
            {drawer.value === "fill" ? <FillDrawer /> : null}
          </div>
        </div>
      ) : null}

      <CommandPalette />
    </Shell>
  );
}
