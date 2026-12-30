import { useEffect, useState } from "preact/hooks";
import { api, fetchPolyBook, fetchPolyHistory, type BoardItem } from "../../api";
import { fmtNum, fmtSigned } from "../../lib/edge";
import { sourceLabel } from "../../lib/verdict";
import { displayEdge, displayMid, fillToken, predQuotes } from "../../store";
import { DepthBars } from "../charts/DepthBars";
import { Sparkline } from "../charts/Sparkline";

export function PredInspector({
  item,
  onFill,
}: {
  item: BoardItem | null;
  onFill: () => void;
}) {
  const [book, setBook] = useState<{ bids: [number, number][]; asks: [number, number][] }>({
    bids: [],
    asks: [],
  });
  const [hist, setHist] = useState<number[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [why, setWhy] = useState<{ rationale: string; counterargument: string } | null>(null);

  useEffect(() => {
    let alive = true;
    const token = item?.yes_token_id;
    if (!token) {
      setBook({ bids: [], asks: [] });
      setHist([]);
      return;
    }
    (async () => {
      try {
        const [b, h] = await Promise.all([fetchPolyBook(token), fetchPolyHistory(token)]);
        if (!alive) return;
        setBook(b);
        setHist(h);
        setErr(null);
      } catch (e) {
        if (alive) setErr(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [item?.yes_token_id]);

  useEffect(() => {
    let alive = true;
    const id = item?.forecast?.id;
    setWhy(null);
    if (id == null) return;
    api
      .forecastDetail(id)
      .then((res) => {
        if (alive) setWhy({ rationale: res.rationale, counterargument: res.counterargument });
      })
      .catch(() => {
        if (alive) setWhy({ rationale: "", counterargument: "" });
      });
    return () => {
      alive = false;
    };
  }, [item?.forecast?.id]);

  if (!item) return <div class="placeholder">Select a market</div>;

  async function decide(action: "take" | "skip") {
    if (!item?.decision) return;
    const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
    if (!token) return;
    await api.decision(item.decision.id, action, token);
  }

  const mid = displayMid(item);
  return (
    <div class="body">
      <h2>{item.question}</h2>
      {item.forecast && item.p != null && mid != null ? (
        <p class="prose">
          AI says <strong>{Math.round(item.p * 100)}%</strong>, market says{" "}
          <strong>{Math.round(mid * 100)}%</strong>
          <span class="muted">
            {" "}
            · {sourceLabel(item.forecast.prompt_version)}
            {item.tag ? ` · ${item.tag}` : ""}
          </span>
        </p>
      ) : (
        <p class="prose muted">No AI forecast for this market yet</p>
      )}
      <div class="kv">
        <span>market</span>
        <span>{item.market_id.slice(0, 18)}…</span>
        <span>live_m</span>
        <span>{fmtNum(mid)}</span>
        <span>bid/ask</span>
        <span>
          {fmtNum(predQuotes.value[item.yes_token_id || ""]?.bid)} /{" "}
          {fmtNum(predQuotes.value[item.yes_token_id || ""]?.ask)}
        </span>
        <span>p</span>
        <span>{fmtNum(item.p)}</span>
        <span>edge</span>
        <span>{fmtSigned(displayEdge(item))}</span>
        <span>risk</span>
        <span>
          {item.decision
            ? `${item.decision.risk_allow ? "ALLOW" : "DENY"} · ${item.decision.risk_reason}`
            : "—"}
        </span>
      </div>
      <div class="section-h">24h price</div>
      <Sparkline values={hist} width={220} height={40} />
      <div class="section-h">book</div>
      {err ? <div class="bad">{err}</div> : <DepthBars bids={book.bids} asks={book.asks} />}
      {item.forecast ? (
        <>
          <div class="section-h">why the AI thinks so</div>
          <p class="prose">{why == null ? "Loading…" : why.rationale || "—"}</p>
          <div class="section-h">strongest case against</div>
          <p class="prose muted">{why == null ? "Loading…" : why.counterargument || "—"}</p>
        </>
      ) : null}
      <div class="exec-actions" style={{ marginTop: "0.75rem" }}>
        <button type="button" disabled={!item.decision} onClick={() => void decide("take")}>
          take
        </button>
        <button type="button" disabled={!item.decision} onClick={() => void decide("skip")}>
          skip
        </button>
        <button type="button" onClick={onFill}>
          log fill
        </button>
      </div>
    </div>
  );
}
