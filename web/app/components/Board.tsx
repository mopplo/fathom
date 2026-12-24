import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { fmtNum } from "../lib/edge";
import {
  boardItems,
  chain,
  commandOpen,
  crypto,
  displayMid,
  drawer,
  execState,
  filteredItems,
  fillToken,
  loadError,
  marketsSub,
  openMarket,
  overview,
  selectedChainKey,
  selectedId,
  selectedItem,
  setFillToken,
  status,
  tab,
  tapeFilter,
  type MarketLane,
  type Tab,
} from "../store";
import { connectBinance } from "../ws/binance";
import { connectPolymarket, type PolyClient } from "../ws/polymarket";
import { AiEvidenceGrid } from "./desk/AiEvidenceGrid";
import { PortfolioStrip } from "./desk/PortfolioStrip";
import { Shell } from "./layout/Shell";
import { OpsDrawer } from "./OpsDrawer";
import { TodayPage } from "./pages/TodayPage";
import { ChainView } from "./views/ChainView";
import { CryptoView } from "./views/CryptoView";
import { PredView } from "./views/PredView";
import { StrategiesView } from "./views/StrategiesView";

const TAB_KEYS: Record<string, Tab> = { "1": "TODAY", "2": "MARKETS", "3": "EVIDENCE", "4": "LEDGER" };
const MARKET_LANES: MarketLane[] = ["PRED", "CRYPTO", "CHAIN"];

export function Board() {
  const [, setTick] = useState(0);
  const refreshedAt = useRef<number | null>(null);
  const [predSort, setPredSort] = useState<"edge" | "m" | "ttl">("edge");
  const polyRef = useRef<PolyClient | null>(null);
  const [journal, setJournal] = useState<{ decisions: unknown[]; trades: unknown[] } | null>(null);
  const [cryptoSym, setCryptoSym] = useState("BTCUSDT");
  const [fillForm, setFillForm] = useState({
    venue: "polymarket",
    market_id: "",
    side: "yes",
    price: "",
    qty: "",
    fee_usd: "0",
    decision_id: "",
    forecast_id: "",
  });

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
    refreshedAt.current = Date.now();
  }

  async function openDrawer(id: "journal" | "fill" | "keys" | "ops") {
    drawer.value = id;
    try {
      if (id === "journal") setJournal(await api.journal());
    } catch (e) {
      loadError.value = e instanceof Error ? e.message : String(e);
    }
  }

  function openFill() {
    const it = selectedItem.value;
    if (it) {
      setFillForm((form) => ({
        ...form,
        market_id: it.market_id,
        decision_id: it.decision ? String(it.decision.id) : "",
        forecast_id: it.forecast ? String(it.forecast.id) : "",
        price: String(displayMid(it) ?? ""),
      }));
    }
    void openDrawer("fill");
  }

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        if (!alive) return;
        await refresh();
      } catch (e) {
        if (alive) loadError.value = e instanceof Error ? e.message : String(e);
      }
    };
    void load();
    const poll = window.setInterval(load, 60_000);
    const flash = window.setInterval(() => setTick((n) => n + 1), 250);
    return () => {
      alive = false;
      window.clearInterval(poll);
      window.clearInterval(flash);
    };
  }, []);

  useEffect(() => {
    const poly = connectPolymarket();
    const bin = connectBinance();
    polyRef.current = poly;
    const ids = boardItems.value.map((i) => i.yes_token_id).filter(Boolean) as string[];
    poly.setAssets(ids);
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
      if (e.key === "?") void openDrawer("keys");
      if (e.key === "o") void openDrawer("ops");
      if (e.key === "f") openFill();
      if (gPending) {
        if (e.key === "j") void openDrawer("journal");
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

  const execOrders = (execState.value?.orders ?? []).filter((o) => {
    const orderLane = String(o.lane || "");
    return !orderLane || orderLane === marketsSub.value;
  });

  const lagMs = refreshedAt.current == null ? null : Date.now() - refreshedAt.current;

  return (
    <Shell
      lagMs={lagMs}
      onKeys={() => void openDrawer("keys")}
      onOps={() => void openDrawer("ops")}
    >
      {tab.value === "TODAY" ? (
        <div class="page">
          <TodayPage />
        </div>
      ) : null}

      {tab.value === "MARKETS" ? (
        <div class="markets">
          <div class="subbar">
            <nav class="subtabs" aria-label="market lanes">
              {MARKET_LANES.map((l) => (
                <button
                  type="button"
                  key={l}
                  class={marketsSub.value === l ? "active" : ""}
                  onClick={() => (marketsSub.value = l)}
                >
                  {l}
                </button>
              ))}
            </nav>
            {marketsSub.value !== "CHAIN" ? (
              <div class="subtabs" aria-label="tape filter">
                {(["ALL", "EXEC"] as const).map((f) => (
                  <button
                    type="button"
                    key={f}
                    class={tapeFilter.value === f ? "active" : ""}
                    onClick={() => (tapeFilter.value = f)}
                  >
                    {f === "ALL" ? "Markets" : "Our orders"}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          <div class="main">
            {marketsSub.value === "PRED" ? (
              <PredView
                predSort={predSort}
                setPredSort={setPredSort}
                execOrders={execOrders}
                onFill={openFill}
              />
            ) : null}
            {marketsSub.value === "CRYPTO" ? (
              <CryptoView symbol={cryptoSym} setSymbol={setCryptoSym} execOrders={execOrders} />
            ) : null}
            {marketsSub.value === "CHAIN" ? <ChainView /> : null}
          </div>
        </div>
      ) : null}

      {tab.value === "EVIDENCE" ? (
        <div class="page">
          <div class="overview">
            <AiEvidenceGrid overview={overview.value} chain={chain.value} />
          </div>
        </div>
      ) : null}

      {tab.value === "LEDGER" ? (
        <div class="page">
          <div class="overview">
            <PortfolioStrip overview={overview.value} execState={execState.value} />
          </div>
          <StrategiesView />
        </div>
      ) : null}

      {drawer.value ? (
        <div class="drawer-backdrop" onClick={() => (drawer.value = null)}>
          <div class="drawer" onClick={(e) => e.stopPropagation()}>
            {drawer.value === "ops" ? <OpsDrawer onRefresh={() => void refresh()} /> : null}
            {drawer.value === "keys" ? (
              <>
                <h2>Keymap</h2>
                <div class="keymap prose">
                  <div>
                    <code>1</code> today · <code>2</code> markets · <code>3</code> evidence ·{" "}
                    <code>4</code> ledger
                  </div>
                  <div>
                    <code>o</code> ops · <code>f</code> log fill · <code>g j</code> journal
                  </div>
                  <div>
                    <code>/</code> search markets · <code>j</code>/<code>k</code> move ·{" "}
                    <code>⌘K</code> command
                  </div>
                </div>
              </>
            ) : null}
            {drawer.value === "journal" ? (
              <>
                <h2>Journal</h2>
                <table>
                  <thead>
                    <tr>
                      <th>id</th>
                      <th>action</th>
                      <th>risk</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(journal?.decisions ?? []).map((d) => {
                      const row = d as Record<string, unknown>;
                      return (
                        <tr key={String(row.id)}>
                          <td>{String(row.id)}</td>
                          <td>{String(row.action)}</td>
                          <td>{row.risk_allow ? "allow" : "deny"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <h3>Trades</h3>
                <table>
                  <thead>
                    <tr>
                      <th>market</th>
                      <th>side</th>
                      <th>settled</th>
                      <th>pnl</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(journal?.trades ?? []).map((t) => {
                      const row = t as Record<string, unknown>;
                      return (
                        <tr key={String(row.id)}>
                          <td>{String(row.market_id)}</td>
                          <td>{String(row.side)}</td>
                          <td>{row.settled ? "yes" : "no"}</td>
                          <td>
                            {row.pnl_usd == null ? "—" : fmtNum(Number(row.pnl_usd), 2)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </>
            ) : null}
            {drawer.value === "fill" ? (
              <>
                <h2>Log fill</h2>
                <form
                  class="form"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
                    if (!token) return;
                    setFillToken(token);
                    await api.fill(
                      {
                        ...fillForm,
                        price: Number(fillForm.price),
                        qty: Number(fillForm.qty),
                        fee_usd: Number(fillForm.fee_usd),
                        decision_id: fillForm.decision_id || null,
                        forecast_id: fillForm.forecast_id || null,
                      },
                      token,
                    );
                    drawer.value = null;
                  }}
                >
                  <label>
                    Token
                    <input
                      type="password"
                      value={fillToken.value}
                      onInput={(e) => setFillToken((e.target as HTMLInputElement).value)}
                    />
                  </label>
                  <label>
                    Market ID
                    <input
                      value={fillForm.market_id}
                      onInput={(e) =>
                        setFillForm({ ...fillForm, market_id: (e.target as HTMLInputElement).value })
                      }
                      required
                    />
                  </label>
                  <label>
                    Side
                    <select
                      value={fillForm.side}
                      onChange={(e) =>
                        setFillForm({ ...fillForm, side: (e.target as HTMLSelectElement).value })
                      }
                    >
                      <option value="yes">yes</option>
                      <option value="no">no</option>
                    </select>
                  </label>
                  <label>
                    Price
                    <input
                      value={fillForm.price}
                      onInput={(e) =>
                        setFillForm({ ...fillForm, price: (e.target as HTMLInputElement).value })
                      }
                      required
                    />
                  </label>
                  <label>
                    Qty
                    <input
                      value={fillForm.qty}
                      onInput={(e) =>
                        setFillForm({ ...fillForm, qty: (e.target as HTMLInputElement).value })
                      }
                      required
                    />
                  </label>
                  <button type="submit">Save fill</button>
                </form>
              </>
            ) : null}
          </div>
        </div>
      ) : null}

      {commandOpen.value ? (
        <div class="cmd-backdrop" onClick={() => (commandOpen.value = false)}>
          <div class="cmd" onClick={(e) => e.stopPropagation()}>
            <h2>Command</h2>
            <div class="group">PAGES</div>
            <ul>
              {(
                [
                  ["Today", "1", () => (tab.value = "TODAY")],
                  ["Markets", "2", () => (tab.value = "MARKETS")],
                  ["Evidence", "3", () => (tab.value = "EVIDENCE")],
                  ["Ledger", "4", () => (tab.value = "LEDGER")],
                ] as const
              ).map(([label, key, fn]) => (
                <li
                  key={label}
                  onClick={() => {
                    fn();
                    commandOpen.value = false;
                  }}
                >
                  <span>{label}</span>
                  <kbd>{key}</kbd>
                </li>
              ))}
            </ul>
            <div class="group">TOOLS</div>
            <ul>
              {(
                [
                  ["Ops", "o", () => void openDrawer("ops")],
                  ["Journal", "g j", () => void openDrawer("journal")],
                  ["Log fill", "f", openFill],
                ] as const
              ).map(([label, key, fn]) => (
                <li
                  key={label}
                  onClick={() => {
                    fn();
                    commandOpen.value = false;
                  }}
                >
                  <span>{label}</span>
                  <kbd>{key}</kbd>
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
    </Shell>
  );
}
