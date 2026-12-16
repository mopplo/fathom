import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { fmtNum, fmtSigned } from "../lib/edge";
import {
  binanceConn,
  boardItems,
  chain,
  commandOpen,
  crypto,
  displayMid,
  drawer,
  execState,
  filteredItems,
  fillToken,
  lane,
  loadError,
  overview,
  polyConn,
  selectedChainKey,
  selectedId,
  selectedItem,
  setFillToken,
  status,
  tapeFilter,
} from "../store";
import { connectBinance } from "../ws/binance";
import { connectPolymarket, type PolyClient } from "../ws/polymarket";
import { ExecPanel } from "./ExecPanel";
import { Overview } from "./Overview";
import { Shell } from "./layout/Shell";
import { ChainView } from "./views/ChainView";
import { CryptoView } from "./views/CryptoView";
import { PredView } from "./views/PredView";
import { StrategiesView } from "./views/StrategiesView";

function connClass(s: string) {
  if (s === "LIVE") return "ok";
  if (s === "STALE" || s === "RECONNECTING") return "warn";
  return "bad";
}

export function Board() {
  const [, setTick] = useState(0);
  const refreshedAt = useRef<number | null>(null);
  const [predSort, setPredSort] = useState<"edge" | "m" | "ttl">("edge");
  const polyRef = useRef<PolyClient | null>(null);
  const [journal, setJournal] = useState<{ decisions: unknown[]; trades: unknown[] } | null>(null);
  const [calibration, setCalibration] = useState<{
    n: number;
    mean_brier_ai: number | null;
    mean_brier_market: number | null;
    ai_beats_market: boolean | null;
    deduped?: {
      n: number;
      mean_brier_ai: number | null;
      mean_brier_market: number | null;
      ai_beats_market: boolean | null;
    };
  } | null>(null);
  const [llmRows, setLlmRows] = useState<unknown[]>([]);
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
    // Overview/status first so the pulse bar fills before the heavier board payload.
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

  async function openDrawer(id: "journal" | "calibration" | "llm" | "fill" | "keys" | "exec") {
    drawer.value = id;
    try {
      if (id === "journal") setJournal(await api.journal());
      if (id === "calibration") setCalibration(await api.calibration());
      if (id === "llm") setLlmRows((await api.llm()).rows);
    } catch (e) {
      loadError.value = e instanceof Error ? e.message : String(e);
    }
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
      if (e.key === "0") lane.value = "OVERVIEW";
      if (e.key === "1") lane.value = "PRED";
      if (e.key === "2") lane.value = "CRYPTO";
      if (e.key === "3") lane.value = "CHAIN";
      if (e.key === "4") lane.value = "STRATEGIES";
      if (e.key === "/") {
        e.preventDefault();
        document.getElementById("board-search")?.focus();
      }
      if (e.key === "?") void openDrawer("keys");
      if (e.key === "e") void openDrawer("exec");
      if (e.key === "f") void openDrawer("fill");
      if (e.key === "j" || e.key === "k") {
        const items = filteredItems.value;
        if (!items.length) return;
        const idx = Math.max(
          0,
          items.findIndex((i) => i.market_id === selectedItem.value?.market_id),
        );
        const next = e.key === "j" ? Math.min(items.length - 1, idx + 1) : Math.max(0, idx - 1);
        selectedId.value = items[next].market_id;
      }
      if (e.key === "g") {
        gPending = true;
        window.setTimeout(() => {
          gPending = false;
        }, 600);
        return;
      }
      if (gPending) {
        if (e.key === "j") void openDrawer("journal");
        if (e.key === "c") void openDrawer("calibration");
        if (e.key === "l") void openDrawer("llm");
        gPending = false;
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        commandOpen.value = !commandOpen.value;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const overall =
    lane.value === "CRYPTO"
      ? binanceConn.value
      : lane.value === "PRED"
        ? polyConn.value
        : lane.value === "OVERVIEW"
          ? overview.value?.heartbeats.exec.health === "ok"
            ? "LIVE"
            : "OFF"
          : "OFF";

  const laneExec = execState.value?.by_lane?.[lane.value === "OVERVIEW" ? "CRYPTO" : lane.value] ?? [];
  const execOrders = (execState.value?.orders ?? []).filter((o) => {
    if (lane.value === "OVERVIEW") return true;
    const orderLane = String(o.lane || "");
    return !orderLane || orderLane === lane.value;
  });

  const lagMs = refreshedAt.current == null ? null : Date.now() - refreshedAt.current;

  return (
    <Shell overall={overall} lagMs={lagMs} onKeys={() => void openDrawer("keys")}>
      <div class="exec-strip">
        {laneExec.length === 0 ? (
          <span class="muted">EXEC · no controls for lane</span>
        ) : (
          laneExec.map((s) => (
            <span key={s.strategy} class="exec-chip">
              <strong>{s.strategy}</strong>
              <span class={s.halted ? "bad" : s.mode === "live" ? "warn" : "ok"}>
                {s.halted ? "HALTED" : s.mode.toUpperCase()}
              </span>
              <span>
                pnl {fmtSigned(s.today_pnl)} / {fmtNum(s.loss_limit, 0)}
              </span>
            </span>
          ))
        )}
        {lane.value === "PRED" || lane.value === "CRYPTO" || lane.value === "CHAIN" ? (
          <span class="exec-chip">
            <button
              type="button"
              class={tapeFilter.value === "ALL" ? "active" : ""}
              onClick={() => {
                tapeFilter.value = "ALL";
              }}
            >
              ALL
            </button>
            <button
              type="button"
              class={tapeFilter.value === "EXEC" ? "active" : ""}
              onClick={() => {
                tapeFilter.value = "EXEC";
              }}
            >
              EXEC
            </button>
          </span>
        ) : null}
        <button type="button" class="exec-chip" onClick={() => void openDrawer("exec")}>
          exec panel
        </button>
      </div>

      <div class="main">
        {lane.value === "STRATEGIES" ? (
          <div style={{ gridColumn: "1 / -1", overflow: "auto" }}>
            <StrategiesView />
          </div>
        ) : null}

        {lane.value === "OVERVIEW" ? (
          <div style={{ gridColumn: "1 / -1" }}>
            <Overview
              overview={overview.value}
              boardItems={boardItems.value}
              chain={chain.value}
              execState={execState.value}
            />
          </div>
        ) : null}

        {lane.value === "PRED" ? (
          <PredView
            predSort={predSort}
            setPredSort={setPredSort}
            execOrders={execOrders}
            onFill={() => {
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
            }}
          />
        ) : null}

        {lane.value === "CRYPTO" ? (
          <CryptoView symbol={cryptoSym} setSymbol={setCryptoSym} execOrders={execOrders} />
        ) : null}

        {lane.value === "CHAIN" ? <ChainView /> : null}
      </div>

      {drawer.value ? (
        <div class="drawer-backdrop" onClick={() => (drawer.value = null)}>
          <div class="drawer" onClick={(e) => e.stopPropagation()}>
            {drawer.value === "keys" ? (
              <>
                <h2>Keymap</h2>
                <div class="keymap prose">
                  <div>
                    <code>0</code> overview · <code>1</code>/<code>2</code>/<code>3</code> lanes ·{" "}
                    <code>4</code> strategies
                  </div>
                  <div>
                    <code>j</code>/<code>k</code> move · <code>e</code> exec · <code>f</code> fill
                  </div>
                  <div>
                    <code>g j</code> journal · <code>g c</code> calibration · <code>g l</code> llm
                  </div>
                </div>
              </>
            ) : null}
            {drawer.value === "exec" ? (
              <>
                <h2>Execution</h2>
                <ExecPanel execState={execState.value} onRefresh={() => void refresh()} />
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
            {drawer.value === "calibration" ? (
              <>
                <h2>Calibration</h2>
                <div class="kv">
                  <span>n</span>
                  <span>{calibration?.n ?? 0}</span>
                  <span>brier_ai</span>
                  <span>{fmtNum(calibration?.mean_brier_ai, 4)}</span>
                  <span>brier_mkt</span>
                  <span>{fmtNum(calibration?.mean_brier_market, 4)}</span>
                  <span>n_deduped</span>
                  <span>{calibration?.deduped?.n ?? 0}</span>
                  <span>brier_ai_deduped</span>
                  <span>{fmtNum(calibration?.deduped?.mean_brier_ai ?? null, 4)}</span>
                  <span>brier_mkt_deduped</span>
                  <span>{fmtNum(calibration?.deduped?.mean_brier_market ?? null, 4)}</span>
                </div>
              </>
            ) : null}
            {drawer.value === "llm" ? (
              <>
                <h2>LLM spend</h2>
                <table>
                  <thead>
                    <tr>
                      <th>date</th>
                      <th>cost</th>
                      <th>calls</th>
                    </tr>
                  </thead>
                  <tbody>
                    {llmRows.map((r) => {
                      const row = r as Record<string, unknown>;
                      return (
                        <tr key={String(row.usage_date)}>
                          <td>{String(row.usage_date)}</td>
                          <td>${fmtNum(Number(row.cost_usd), 4)}</td>
                          <td>{String(row.calls)}</td>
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
            <div class="group">LANES</div>
            <ul>
              {(
                [
                  ["Overview", "0", () => (lane.value = "OVERVIEW")],
                  ["PRED", "1", () => (lane.value = "PRED")],
                  ["CRYPTO", "2", () => (lane.value = "CRYPTO")],
                  ["CHAIN", "3", () => (lane.value = "CHAIN")],
                  ["Strategies", "4", () => (lane.value = "STRATEGIES")],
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
                  ["Exec", "e", () => void openDrawer("exec")],
                  ["Journal", "g j", () => void openDrawer("journal")],
                  ["Fill", "f", () => void openDrawer("fill")],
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
