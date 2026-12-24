import { Fragment } from "preact";
import { useEffect, useState } from "preact/hooks";
import { api } from "../../api";
import { fmtNum } from "../../lib/edge";
import { orderReason } from "../../lib/verdict";
import { openFill } from "../../store";
import { EmptyState } from "../EmptyState";

type StatusFilter = "all" | "filled" | "rejected";
const SHOWN = 200;

export function OrdersBlotter() {
  const [orders, setOrders] = useState<Array<Record<string, unknown>> | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [openId, setOpenId] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .orders()
      .then((res) => {
        if (!alive) return;
        setOrders(res.orders);
        setTotal(res.total ?? res.orders.length);
        setError(res.error || "");
      })
      .catch((e) => {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
  }, []);

  const matching = (orders ?? []).filter((o) => {
    if (filter === "filled") return o.status === "filled" || o.status === "partial";
    if (filter === "rejected") return o.status === "rejected";
    return true;
  });
  const rows = matching.slice(0, SHOWN);

  return (
    <section class="ov-card">
      <div class="section-h-bar">
        <span>
          ORDERS{total != null ? ` · ${total}` : ""}
          {matching.length > SHOWN ? <span class="muted"> · newest {SHOWN} shown</span> : null}
        </span>
        <span class="bar-actions">
          {(["all", "filled", "rejected"] as const).map((f) => (
            <button
              type="button"
              key={f}
              class={`link-btn ${filter === f ? "active" : ""}`}
              onClick={() => setFilter(f)}
            >
              {f}
            </button>
          ))}
          <button type="button" class="link-btn" onClick={openFill}>
            Log fill
          </button>
        </span>
      </div>
      {error ? <p class="bad">{error}</p> : null}
      {orders == null && !error ? (
        <EmptyState title="Loading…" />
      ) : rows.length === 0 ? (
        <EmptyState title="No orders" reason="The runner logs an order each time a strategy fires" />
      ) : (
        <table class="desk-table">
          <thead>
            <tr>
              <th>time (UTC)</th>
              <th>strategy</th>
              <th>order</th>
              <th>status</th>
              <th class="num">qty</th>
              <th class="num">px</th>
              <th>why</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((o) => {
              const id = String(o.id);
              const open = openId === id;
              const status = String(o.status ?? "");
              const px = Number(o.limit_price);
              return (
                <Fragment key={id}>
                  <tr class={open ? "active" : ""} onClick={() => setOpenId(open ? "" : id)}>
                    <td class="muted">{String(o.created_at ?? "").replace("T", " ").slice(5, 16)}</td>
                    <td>{String(o.strategy).replace(/_paper$/, "")}</td>
                    <td>
                      {String(o.side)} {String(o.title || o.symbol_or_market || "")}
                    </td>
                    <td class={status === "filled" ? "ok" : status === "rejected" ? "bad" : "muted"}>
                      {status}
                      {o.reject_reason ? <span class="muted"> · {String(o.reject_reason)}</span> : null}
                    </td>
                    <td class="num">{fmtNum(Number(o.qty), 4)}</td>
                    <td class="num">{fmtNum(px, px >= 100 ? 2 : 4)}</td>
                    <td class="muted reason">{orderReason(o)}</td>
                  </tr>
                  {open ? (
                    <tr class="snap-row">
                      <td colSpan={7}>
                        <pre class="prose">
                          {o.quote_snapshot
                            ? JSON.stringify(o.quote_snapshot, null, 2)
                            : "No quote snapshot stored for this order"}
                        </pre>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
