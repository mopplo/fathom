import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { fmtNum, fmtSigned } from "../lib/edge";
import {
  binanceConn,
  boardItems,
  chain,
  commandOpen,
  crypto,
  cryptoQuotes,
  displayDelta,
  displayEdge,
  displayMid,
  drawer,
  execState,
  filteredItems,
  fillToken,
  lane,
  loadError,
  overview,
  polyConn,
  predQuotes,
  selectedChainKey,
  selectedChainPair,
  selectedId,
  selectedItem,
  setFillToken,
  status,
  tapeFilter,
} from "../store";
import { connectBinance } from "../ws/binance";
import { connectPolymarket, type PolyClient } from "../ws/polymarket";
import { EmptyState } from "./EmptyState";
import { ExecPanel } from "./ExecPanel";
import { Overview } from "./Overview";
import { SystemPulse } from "./SystemPulse";
import { TopBar } from "./TopBar";
import { ChainInspector } from "./inspectors/ChainInspector";
import { CryptoInspector } from "./inspectors/CryptoInspector";
import { PredInspector } from "./inspectors/PredInspector";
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

  const predRows = [...filteredItems.value].sort((a, b) => {
    if (predSort === "m") return (displayMid(b) ?? 0) - (displayMid(a) ?? 0);
    if (predSort === "ttl") return (a.hours_to_end ?? 1e12) - (b.hours_to_end ?? 1e12);
    return (displayEdge(b) ?? -999) - (displayEdge(a) ?? -999);
  });
  const lagMs = refreshedAt.current == null ? null : Date.now() - refreshedAt.current;

  return (
    <div class="board board-v4">
      <TopBar overall={overall} />
      <SystemPulse overview={overview.value} />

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
        {lane.value !== "OVERVIEW" ? (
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
          <>
            <aside class="watch">
              <div class="section-h">WATCHLIST</div>
              <ul>
                {filteredItems.value.map((item) => (
                  <li
                    key={item.market_id}
                    class={selectedItem.value?.market_id === item.market_id ? "active" : ""}
                    onClick={() => {
                      selectedId.value = item.market_id;
                    }}
                  >
                    <div class="q">{item.question}</div>
                    <div class="meta">
                      {item.edge != null ? (
                        <span class={`chip ${(item.edge ?? 0) >= 0 ? "ok" : "bad"}`}>
                          edge {fmtSigned(item.edge)}
                        </span>
                      ) : (
                        "no fcst"
                      )}{" "}
                      · m {fmtNum(displayMid(item))}
                    </div>
                  </li>
                ))}
              </ul>
            </aside>
            <section class="tape">
              {tapeFilter.value === "EXEC" ? (
                <>
                  <div class="tape-head">
                    <span>EXEC</span>
                    <span class="num">SIDE</span>
                    <span class="num">STATUS</span>
                    <span class="num">MODE</span>
                    <span class="num">QTY</span>
                    <span class="num">PX</span>
                  </div>
                  {execOrders.length === 0 ? (
                    <EmptyState
                      title="NO_EXEC"
                      reason={overview.value?.empty_reasons.PRED}
                    />
                  ) : (
                    execOrders.map((o) => (
                      <div key={String(o.id)} class="row">
                        <span class="q">
                          {String(o.strategy)} · {String(o.symbol_or_market)}
                          {o.reject_reason ? ` · ${String(o.reject_reason)}` : ""}
                        </span>
                        <span class="num">{String(o.side)}</span>
                        <span
                          class={`num ${o.status === "filled" ? "ok" : o.status === "rejected" ? "bad" : ""}`}
                        >
                          {String(o.status)}
                        </span>
                        <span class="num">{String(o.mode)}</span>
                        <span class="num">{fmtNum(Number(o.qty), 4)}</span>
                        <span class="num">{fmtNum(Number(o.limit_price), 4)}</span>
                      </div>
                    ))
                  )}
                </>
              ) : filteredItems.value.length === 0 ? (
                <EmptyState title="NO_SIGNAL" reason={overview.value?.empty_reasons.PRED} />
              ) : (
                <>
                  <div class="tape-head">
                    <span>QUESTION</span>
                    <button
                      type="button"
                      class={predSort === "m" ? "active" : ""}
                      onClick={() => setPredSort("m")}
                    >
                      M
                    </button>
                    <span class="num">ΔM</span>
                    <span class="num">P</span>
                    <button
                      type="button"
                      class={predSort === "edge" ? "active" : ""}
                      onClick={() => setPredSort("edge")}
                    >
                      EDGE
                    </button>
                    <button
                      type="button"
                      class={predSort === "ttl" ? "active" : ""}
                      onClick={() => setPredSort("ttl")}
                    >
                      TTL
                    </button>
                  </div>
                  {predRows.map((item) => {
                    const mid = displayMid(item);
                    const delta = displayDelta(item);
                    const edge = displayEdge(item);
                    const q = item.yes_token_id ? predQuotes.value[item.yes_token_id] : undefined;
                    const flashing = Boolean(q && q.flashUntil > Date.now());
                    const flashClass =
                      flashing && delta != null ? (delta >= 0 ? "flash-up" : "flash-down") : "";
                    return (
                      <div
                        key={item.market_id}
                        class={`row ${selectedItem.value?.market_id === item.market_id ? "active" : ""} ${flashClass}`}
                        onClick={() => {
                          selectedId.value = item.market_id;
                        }}
                      >
                        <span class="q">{item.question}</span>
                        <span class="num">{fmtNum(mid)}</span>
                        <span
                          class={`num ${delta != null && delta >= 0 ? "ok" : delta != null ? "bad" : ""}`}
                        >
                          {fmtSigned(delta)}
                        </span>
                        <span class="num">{fmtNum(item.p)}</span>
                        <span
                          class={`num ${edge != null && edge >= 0 ? "ok" : edge != null ? "bad" : ""}`}
                        >
                          {fmtSigned(edge)}
                        </span>
                        <span class="num muted">
                          {item.hours_to_end == null ? "—" : `${item.hours_to_end.toFixed(0)}h`}
                        </span>
                      </div>
                    );
                  })}
                </>
              )}
            </section>
            <aside class="inspector">
              <div class="section-h">INSPECTOR</div>
              <PredInspector
                item={selectedItem.value}
                onFill={() => {
                  const it = selectedItem.value;
                  if (it) {
                    setFillForm((f) => ({
                      ...f,
                      market_id: it.market_id,
                      decision_id: it.decision ? String(it.decision.id) : "",
                      forecast_id: it.forecast ? String(it.forecast.id) : "",
                      price: String(displayMid(it) ?? ""),
                    }));
                  }
                  void openDrawer("fill");
                }}
              />
            </aside>
          </>
        ) : null}

        {lane.value === "CRYPTO" ? (
          <>
            <section class="tape">
              {tapeFilter.value === "EXEC" ? (
                <>
                  <div class="tape-head">
                    <span>EXEC</span>
                    <span class="num">SIDE</span>
                    <span class="num">STATUS</span>
                    <span class="num">MODE</span>
                    <span class="num">QTY</span>
                    <span class="num">PX</span>
                  </div>
                  {execOrders.length === 0 ? (
                    <EmptyState title="NO_EXEC" reason={overview.value?.empty_reasons.CRYPTO} />
                  ) : (
                    execOrders.map((o) => (
                      <div key={String(o.id)} class="row">
                        <span class="q">
                          {String(o.strategy)} · {String(o.symbol_or_market)}
                        </span>
                        <span class="num">{String(o.side)}</span>
                        <span class="num">{String(o.status)}</span>
                        <span class="num">{String(o.mode)}</span>
                        <span class="num">{fmtNum(Number(o.qty), 6)}</span>
                        <span class="num">{fmtNum(Number(o.limit_price), 2)}</span>
                      </div>
                    ))
                  )}
                </>
              ) : (
                <>
                  <div class="tape-head">
                    <span>SYMBOL</span>
                    <span class="num">LAST</span>
                    <span class="num">POS</span>
                    <span class="num">AVG</span>
                    <span class="num">EQ</span>
                    <span class="num">WS</span>
                  </div>
                  {(crypto.value?.symbols ?? ["BTCUSDT", "ETHUSDT"]).map((sym) => {
                    const q = cryptoQuotes.value[sym];
                    const pos = (crypto.value?.positions ?? []).find((p) => p.symbol === sym);
                    const flashing = Boolean(q && q.flashUntil > Date.now());
                    return (
                      <div
                        key={sym}
                        class={`row ${cryptoSym === sym ? "active" : ""} ${flashing ? "flash-up" : ""}`}
                        onClick={() => setCryptoSym(sym)}
                      >
                        <span class="q">{sym}</span>
                        <span class="num">{fmtNum(q?.last ?? q?.mid, 2)}</span>
                        <span class="num">{pos ? fmtNum(Number(pos.qty), 6) : "—"}</span>
                        <span class="num">{pos ? fmtNum(Number(pos.avg_price), 2) : "—"}</span>
                        <span class="num">{fmtNum(crypto.value?.equity_usd, 2)}</span>
                        <span class={`num ${connClass(binanceConn.value)}`}>{binanceConn.value}</span>
                      </div>
                    );
                  })}
                </>
              )}
            </section>
            <aside class="inspector">
              <div class="section-h">INSPECTOR</div>
              <CryptoInspector
                symbol={cryptoSym}
                position={(crypto.value?.positions ?? []).find((p) => p.symbol === cryptoSym)}
              />
            </aside>
          </>
        ) : null}

        {lane.value === "CHAIN" ? (
          <>
            <aside class="watch">
              <div class="section-h">PAIRS</div>
              {(chain.value?.pairs ?? []).length === 0 ? (
                <EmptyState title="NO_PAIRS" reason={overview.value?.empty_reasons.CHAIN} />
              ) : (
                <ul>
                  {(chain.value?.pairs ?? []).map((p) => {
                    const key = `${p.chain_id}:${p.pair_address}`;
                    return (
                      <li
                        key={key}
                        class={selectedChainKey.value === key ? "active" : ""}
                        onClick={() => {
                          selectedChainKey.value = key;
                        }}
                      >
                        <div class="q">
                          {String(p.base_symbol)}/{String(p.quote_symbol)}
                        </div>
                        <div class="meta">
                          {String(p.chain_id)} · vol {fmtNum(Number(p.volume_h24), 0)}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </aside>
            <section class="tape">
              <div class="tape-head">
                <span>SIGNAL</span>
                <span class="num">KIND</span>
                <span class="num">SCORE</span>
                <span class="num">CHAIN</span>
              </div>
              {(chain.value?.signals ?? []).length === 0 ? (
                <EmptyState title="NO_SIGNALS" reason={overview.value?.empty_reasons.CHAIN} />
              ) : (
                (chain.value?.signals ?? []).map((s) => (
                  <div
                    key={String(s.id)}
                    class="row"
                    onClick={() => {
                      selectedChainKey.value = `${s.chain_id}:${s.pair_address}`;
                    }}
                  >
                    <span class="q">{String(s.reason)}</span>
                    <span class="num">{String(s.kind)}</span>
                    <span class="num">{fmtNum(Number(s.score), 2)}</span>
                    <span class="num">{String(s.chain_id)}</span>
                  </div>
                ))
              )}
            </section>
            <aside class="inspector">
              <div class="section-h">INSPECTOR</div>
              <ChainInspector
                pair={selectedChainPair.value}
                signals={chain.value?.signals ?? []}
              />
            </aside>
          </>
        ) : null}
      </div>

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
        <button type="button" onClick={() => void openDrawer("keys")}>
          ? keys
        </button>
      </footer>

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
    </div>
  );
}
