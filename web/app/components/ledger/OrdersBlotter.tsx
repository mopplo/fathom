import { Fragment } from "preact";
import { useEffect, useState } from "preact/hooks";
import { api } from "../../api";
import { fmtNum } from "../../lib/edge";
import { orderReason } from "../../lib/verdict";
import { openFill } from "../../store";
import { EmptyState } from "../EmptyState";

type StatusFilter = "all" | "filled" | "rejected";
const PAGE_SIZE = 50;

export function OrdersBlotter() {
  const [orders, setOrders] = useState<Array<Record<string, unknown>> | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState("");
  const [details, setDetails] = useState<Record<string, { quote?: unknown; error?: string }>>({});

  useEffect(() => {
    let alive = true;
    setOrders(null);
    setError("");
    api
      .orders({ limit: PAGE_SIZE, offset: page * PAGE_SIZE, status: filter })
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
  }, [filter, page]);

  useEffect(() => {
    if (!openId) return;
    let alive = true;
    api
      .orderDetail(openId)
      .then((res) => {
        if (alive) setDetails((d) => ({ ...d, [openId]: { quote: res.quote_snapshot, error: res.error } }));
      })
      .catch((e) => {
        if (alive) {
          setDetails((d) => ({
            ...d,
            [openId]: { error: e instanceof Error ? e.message : String(e) },
          }));
        }
      });
    return () => {
      alive = false;
    };
  }, [openId]);

  const rows = orders ?? [];
  const pages = Math.max(1, Math.ceil((total ?? 0) / PAGE_SIZE));

  return (
    <section class="ov-card">
      <div class="section-h-bar">
        <span>
          ORDERS{total != null ? ` · ${total}` : ""}
          {total != null && total > 0 ? (
            <span class="muted">
              {" "}· {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)}
            </span>
          ) : null}
        </span>
        <span class="bar-actions">
          {(["all", "filled", "rejected"] as const).map((f) => (
            <button
              type="button"
              key={f}
              class={`link-btn ${filter === f ? "active" : ""}`}
              onClick={() => {
                setFilter(f);
                setPage(0);
                setOpenId("");
              }}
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
              const px = Number(o.fill_price ?? o.limit_price);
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
                      {o.data_flag === "legacy_price" ? (
                        <span class="muted" title="Simulated before current order-book pricing; retained for history">
                          {" "}· legacy price
                        </span>
                      ) : o.data_flag === "legacy_reset" ? (
                        <span class="muted" title="Closed a legacy position to start a new paper evaluation">
                          {" "}· reset close
                        </span>
                      ) : null}
                    </td>
                    <td class="num">{fmtNum(Number(o.qty), 4)}</td>
                    <td class="num">{fmtNum(px, px >= 100 ? 2 : 4)}</td>
                    <td class="muted reason">{orderReason(o)}</td>
                  </tr>
                  {open ? (
                    <tr class="snap-row">
                      <td colSpan={7}>
                        <pre class="prose">
                          {details[id]?.error
                            ? details[id]?.error
                            : !details[id]
                              ? "Loading…"
                              : details[id]?.quote
                                ? JSON.stringify(details[id]?.quote, null, 2)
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
      {pages > 1 ? (
        <div class="section-h-bar" style={{ marginTop: "0.6rem" }}>
          <button
            type="button"
            class="link-btn"
            disabled={page === 0 || orders == null}
            onClick={() => {
              setPage((p) => Math.max(0, p - 1));
              setOpenId("");
            }}
          >
            Newer
          </button>
          <span class="muted">
            page {page + 1} / {pages}
          </span>
          <button
            type="button"
            class="link-btn"
            disabled={page + 1 >= pages || orders == null}
            onClick={() => {
              setPage((p) => p + 1);
              setOpenId("");
            }}
          >
            Older
          </button>
        </div>
      ) : null}
    </section>
  );
}
