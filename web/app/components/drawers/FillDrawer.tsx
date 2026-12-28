import { useState } from "preact/hooks";
import { api } from "../../api";
import { drawer, fillDraft, fillToken, setFillToken, type FillDraft } from "../../store";

export function FillDrawer() {
  const form = fillDraft.value;
  const [error, setError] = useState("");
  const set = (patch: Partial<FillDraft>) => {
    fillDraft.value = { ...fillDraft.value, ...patch };
  };

  return (
    <>
      <h2>Log fill</h2>
      <form
        class="form"
        onSubmit={async (e) => {
          e.preventDefault();
          const token = fillToken.value || window.prompt("FILL_FORM_TOKEN") || "";
          if (!token) return;
          setFillToken(token);
          try {
            await api.fill(
              {
                ...form,
                price: Number(form.price),
                qty: Number(form.qty),
                fee_usd: Number(form.fee_usd),
                decision_id: form.decision_id || null,
                forecast_id: form.forecast_id || null,
              },
              token,
            );
            drawer.value = null;
          } catch (err) {
            setError(err instanceof Error ? err.message : String(err));
          }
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
            value={form.market_id}
            onInput={(e) => set({ market_id: (e.target as HTMLInputElement).value })}
            required
          />
        </label>
        <label>
          Side
          <select
            value={form.side}
            onChange={(e) => set({ side: (e.target as HTMLSelectElement).value })}
          >
            <option value="yes">yes</option>
            <option value="no">no</option>
          </select>
        </label>
        <label>
          Price
          <input
            value={form.price}
            onInput={(e) => set({ price: (e.target as HTMLInputElement).value })}
            required
          />
        </label>
        <label>
          Qty
          <input
            value={form.qty}
            onInput={(e) => set({ qty: (e.target as HTMLInputElement).value })}
            required
          />
        </label>
        {error ? <p class="bad">{error}</p> : null}
        <button type="submit">Save fill</button>
      </form>
    </>
  );
}
