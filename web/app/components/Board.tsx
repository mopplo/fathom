import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "../api";
import { fmtNum, fmtSigned } from "../lib/edge";
import {
  binanceConn,
  boardItems,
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
  polyConn,
  predQuotes,
  query,
  selectedId,
  selectedItem,
  setFillToken,
  status,
  tapeFilter,
} from "../store";
import { connectBinance } from "../ws/binance";
import { connectPolymarket, type PolyClient } from "../ws/polymarket";

function connClass(s: string) {
  if (s === "LIVE") return "ok";
  if (s === "STALE" || s === "RECONNECTING") return "warn";
  return "bad";
}

export function Board() {
  const [, setTick] = useState(0);
  const polyRef = useRef<PolyClient | null>(null);
  const [journal, setJournal] = useState<{ decisions: unknown[]; trades: unknown[] } | null>(null);
  const [calibration, setCalibration] = useState<{
    n: number;
    mean_brier_ai: number | null;
    mean_brier_market: number | null;
    ai_beats_market: boolean | null;
  } | null>(null);
  const [llmRows, setLlmRows] = useState<unknown[]>([]);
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

  async function openDrawer(id: "journal" | "calibration" | "llm" | "fill" | "keys") {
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
        const [b, c, s, e] = await Promise.all([
          api.board(),
          api.crypto(),
          api.status(),
          api.exec().catch(() => null),
        ]);
        if (!alive) return;
        boardItems.value = b.items;
        crypto.value = c;
        status.value = s;
        if (e) execState.value = e;
        loadError.value = s.error;
        if (!selectedId.value && b.items[0]) selectedId.value = b.items[0].market_id;
        const ids = b.items.map((i) => i.yes_token_id).filter(Boolean) as string[];
        polyRef.current?.setAssets(ids);
      } catch (e) {
        if (alive) loadError.value = e instanceof Error ? e.message : String(e);
      }
    };
    load();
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
      polyRef.current = null;
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        return;
      }
      if (e.key === "/" && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        document.getElementById("board-search")?.focus();
        return;
      }
      if (e.key === "?" || (e.shiftKey && e.key === "/")) {
        e.preventDefault();
        void openDrawer(drawer.value === "keys" ? "keys" : "keys");
        drawer.value = drawer.value === "keys" ? null : "keys";
        return;
      }
      if (e.key === "Escape") {
        drawer.value = null;
        commandOpen.value = false;
        return;
      }
      if (e.key === "1") lane.value = "PRED";
      if (e.key === "2") lane.value = "CRYPTO";
      if (e.key === "3") lane.value = "CHAIN";
      if (e.key === "f") {
        const item = selectedItem.value;
        if (item) {
          setFillForm((f) => ({
            ...f,
            market_id: item.market_id,
            decision_id: item.decision?.id ? String(item.decision.id) : "",
            forecast_id: item.forecast?.id ? String(item.forecast.id) : "",
            price: String(displayMid(item) ?? item.yes_price ?? ""),
          }));
        }
        void openDrawer("fill");
      }
      if (e.key === "g") {
        const next = (ev: KeyboardEvent) => {
          window.removeEventListener("keydown", next);
          if (ev.key === "j") void openDrawer("journal");
          if (ev.key === "c") void openDrawer("calibration");
          if (ev.key === "l") void openDrawer("llm");
        };
        window.addEventListener("keydown", next, { once: true });
      }
      const items = filteredItems.value;
      const cur = selectedId.value || items[0]?.market_id;
      const idx = Math.max(0, items.findIndex((i) => i.market_id === cur));
      if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const n = items[Math.min(items.length - 1, idx + 1)];
        if (n) selectedId.value = n.market_id;
      }
      if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const n = items[Math.max(0, idx - 1)];
        if (n) selectedId.value = n.market_id;
      }
      if ((e.key === "t" || e.key === "s") && selectedItem.value?.decision?.id) {
        const action = e.key === "t" ? "take" : "skip";
        const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
        if (!token) return;
        setFillToken(token);
        api.decision(selectedItem.value.decision.id, action, token).catch((err) => {
          loadError.value = String(err);
        });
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
    lane.value === "CRYPTO" ? binanceConn.value : lane.value === "PRED" ? polyConn.value : "OFF";

  const laneExec = execState.value?.by_lane?.[lane.value] ?? [];
  const execOrders = (execState.value?.orders ?? []).filter((o) => {
    const orderLane = String(o.lane || "");
    return !orderLane || orderLane === lane.value;
  });

  return (
    <div class="board">
      <header class="topbar">
        <div class="brand">
          FATHOM<span>.</span>
        </div>
        <div class="live">
          <span class={`dot ${connClass(overall)}`} />
          {overall}
        </div>
        <div class="lanes">
          {(["PRED", "CRYPTO", "CHAIN"] as const).map((l) => (
            <button
              type="button"
              class={lane.value === l ? "active" : ""}
              onClick={() => {
                lane.value = l;
              }}
            >
              {l}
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

      <div class="exec-strip">
        {laneExec.length === 0 ? (
          <span class="muted">EXEC · no controls</span>
        ) : (
          laneExec.map((s) => {
            const room = s.loss_limit + s.today_pnl;
            return (
              <span key={s.strategy} class="exec-chip">
                <strong>{s.strategy}</strong>
                <span class={s.halted ? "bad" : s.mode === "live" ? "warn" : "ok"}>
                  {s.halted ? "HALTED" : s.mode.toUpperCase()}
                </span>
                <span>
                  pnl {fmtSigned(s.today_pnl)} / limit {fmtNum(s.loss_limit, 0)}
                </span>
                <span class={room < 0 ? "bad" : "muted"}>room {fmtNum(room, 2)}</span>
              </span>
            );
          })
        )}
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
      </div>

      <div class="main">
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
                      {item.tag || "—"} · m {fmtNum(displayMid(item))}
                    </div>
                  </li>
                ))}
              </ul>
            </aside>
            <section class="tape">
              {tapeFilter.value === "EXEC" ? (
                <>
                  <div class="tape-head">
                    <span>EXEC ORDER</span>
                    <span class="num">SIDE</span>
                    <span class="num">STATUS</span>
                    <span class="num">MODE</span>
                    <span class="num">QTY</span>
                    <span class="num">PX</span>
                  </div>
                  {execOrders.length === 0 ? (
                    <div class="placeholder">NO_EXEC — wait for fathom-exec paper ticks</div>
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
              ) : (
                <>
              <div class="tape-head">
                <span>QUESTION</span>
                <span class="num">M</span>
                <span class="num">ΔM</span>
                <span class="num">P</span>
                <span class="num">EDGE</span>
                <span class="num">TTL</span>
              </div>
              {filteredItems.value.length === 0 ? (
                <div class="placeholder">NO_SIGNAL — wait for scan candidates</div>
              ) : (
                filteredItems.value.map((item) => {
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
                })
              )}
                </>
              )}
            </section>
            <aside class="inspector">
              <div class="section-h">INSPECTOR</div>
              {selectedItem.value ? (
                <div class="body">
                  <h2>{selectedItem.value.question}</h2>
                  <div class="kv">
                    <span>market</span>
                    <span>{selectedItem.value.market_id.slice(0, 18)}…</span>
                    <span>live_m</span>
                    <span>{fmtNum(displayMid(selectedItem.value))}</span>
                    <span>bid/ask</span>
                    <span>
                      {fmtNum(predQuotes.value[selectedItem.value.yes_token_id || ""]?.bid)} /{" "}
                      {fmtNum(predQuotes.value[selectedItem.value.yes_token_id || ""]?.ask)}
                    </span>
                    <span>p</span>
                    <span>{fmtNum(selectedItem.value.p)}</span>
                    <span>edge</span>
                    <span>{fmtSigned(displayEdge(selectedItem.value))}</span>
                    <span>liq</span>
                    <span>{fmtNum(selectedItem.value.liquidity, 0)}</span>
                    <span>risk</span>
                    <span>
                      {selectedItem.value.decision
                        ? `${selectedItem.value.decision.risk_allow ? "ALLOW" : "DENY"} · ${selectedItem.value.decision.risk_reason}`
                        : "—"}
                    </span>
                  </div>
                  <div class="actions">
                    <button
                      type="button"
                      disabled={!selectedItem.value.decision?.id}
                      onClick={() => {
                        const d = selectedItem.value?.decision;
                        if (!d) return;
                        const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
                        if (!token) return;
                        setFillToken(token);
                        void api.decision(d.id, "take", token);
                      }}
                    >
                      TAKE (t)
                    </button>
                    <button
                      type="button"
                      disabled={!selectedItem.value.decision?.id}
                      onClick={() => {
                        const d = selectedItem.value?.decision;
                        if (!d) return;
                        const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
                        if (!token) return;
                        setFillToken(token);
                        void api.decision(d.id, "skip", token);
                      }}
                    >
                      SKIP (s)
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const item = selectedItem.value;
                        if (item) {
                          setFillForm((f) => ({
                            ...f,
                            market_id: item.market_id,
                            decision_id: item.decision?.id ? String(item.decision.id) : "",
                            forecast_id: item.forecast?.id ? String(item.forecast.id) : "",
                            price: String(displayMid(item) ?? item.yes_price ?? ""),
                          }));
                        }
                        void openDrawer("fill");
                      }}
                    >
                      FILL (f)
                    </button>
                  </div>
                  {selectedItem.value.forecast ? (
                    <>
                      <div class="muted">RATIONALE</div>
                      <div class="prose">{selectedItem.value.forecast.rationale}</div>
                      <div class="muted">COUNTER</div>
                      <div class="prose">{selectedItem.value.forecast.counterargument}</div>
                    </>
                  ) : (
                    <div class="muted">No forecast yet.</div>
                  )}
                </div>
              ) : (
                <div class="placeholder">Select a market</div>
              )}
            </aside>
          </>
        ) : null}

        {lane.value === "CRYPTO" ? (
          <section class="tape" style={{ gridColumn: "1 / -1" }}>
            {tapeFilter.value === "EXEC" ? (
              <>
                <div class="tape-head">
                  <span>EXEC ORDER</span>
                  <span class="num">SIDE</span>
                  <span class="num">STATUS</span>
                  <span class="num">MODE</span>
                  <span class="num">QTY</span>
                  <span class="num">PX</span>
                </div>
                {execOrders.length === 0 ? (
                  <div class="placeholder">NO_EXEC — wait for fathom-exec</div>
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
                    <div key={sym} class={`row ${flashing ? "flash-up" : ""}`}>
                      <span class="q">{sym}</span>
                      <span class="num">{fmtNum(q?.last ?? q?.mid, 2)}</span>
                      <span class="num">{pos ? fmtNum(Number(pos.qty), 6) : "—"}</span>
                      <span class="num">{pos ? fmtNum(Number(pos.avg_price), 2) : "—"}</span>
                      <span class="num">{fmtNum(crypto.value?.equity_usd, 2)}</span>
                      <span class={`num ${connClass(binanceConn.value)}`}>{binanceConn.value}</span>
                    </div>
                  );
                })}
                <div class="placeholder" style={{ textAlign: "left", padding: "0.75rem" }}>
                  Paper fills: {(crypto.value?.fills ?? []).length} · equity $
                  {fmtNum(crypto.value?.equity_usd, 2)}
                </div>
              </>
            )}
          </section>
        ) : null}

        {lane.value === "CHAIN" ? (
          <div class="placeholder" style={{ gridColumn: "1 / -1" }}>
            CHAIN · NO_FEED
            <div class="muted" style={{ marginTop: "0.5rem" }}>
              On-chain lane reserved. No mock data in v0.2.
            </div>
          </div>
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
          last_scan{" "}
          <strong>
            {status.value?.last_scan
              ? `${status.value.last_scan.status} ${String(status.value.last_scan.started_at || "").slice(0, 19)}`
              : "—"}
          </strong>
        </span>
        {loadError.value ? <span class="bad">{loadError.value}</span> : null}
        <button type="button" onClick={() => void openDrawer("keys")}>
          ? keys
        </button>
      </footer>

      {drawer.value ? (
        <div
          class="drawer-backdrop"
          onClick={() => {
            drawer.value = null;
          }}
        >
          <div
            class="drawer"
            onClick={(e) => {
              e.stopPropagation();
            }}
          >
            {drawer.value === "keys" ? (
              <>
                <h2>Keymap</h2>
                <div class="keymap prose">
                  <div>
                    <code>1</code>/<code>2</code>/<code>3</code> lanes
                  </div>
                  <div>
                    <code>j</code>/<code>k</code> move · <code>t</code>/<code>s</code> take/skip ·{" "}
                    <code>f</code> fill
                  </div>
                  <div>
                    <code>g j</code> journal · <code>g c</code> calibration · <code>g l</code> llm
                  </div>
                  <div>
                    <code>/</code> search · <code>?</code> keymap · <code>esc</code> close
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
                  <span>edge?</span>
                  <span>
                    {calibration?.ai_beats_market == null
                      ? "—"
                      : calibration.ai_beats_market
                        ? "AI better"
                        : "market better"}
                  </span>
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
        <div
          class="cmd-backdrop"
          onClick={() => {
            commandOpen.value = false;
          }}
        >
          <div
            class="cmd"
            onClick={(e) => {
              e.stopPropagation();
            }}
          >
            <h2>Command</h2>
            <ul>
              {(
                [
                  ["Journal", () => void openDrawer("journal")],
                  ["Calibration", () => void openDrawer("calibration")],
                  ["LLM", () => void openDrawer("llm")],
                  ["Fill", () => void openDrawer("fill")],
                  ["PRED", () => (lane.value = "PRED")],
                  ["CRYPTO", () => (lane.value = "CRYPTO")],
                  ["CHAIN", () => (lane.value = "CHAIN")],
                ] as const
              ).map(([label, fn]) => (
                <li
                  key={label}
                  onClick={() => {
                    fn();
                    commandOpen.value = false;
                  }}
                >
                  {label}
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
    </div>
  );
}
