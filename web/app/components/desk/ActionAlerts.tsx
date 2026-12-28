import type { DeskAlert } from "../../api";
import { tab } from "../../store";

export function ActionAlerts({ alerts }: { alerts: DeskAlert[] }) {
  if (!alerts.length) return null;

  return (
    <section class="desk-alerts" aria-label="active risk and pipeline alerts">
      {alerts.map((a) => {
        const dotCls = a.level === "bad" ? "bad" : a.level === "warn" ? "warn" : "ok";
        return (
          <div key={a.id} class={`desk-alert alert-${a.level}`}>
            <span class={`dot ${dotCls}`} />
            <span class="chip">{a.lane}</span>
            <strong class="alert-title">{a.title}</strong>
            <span class="alert-detail">{a.detail}</span>
            {a.lane === "PRED" || a.lane === "CRYPTO" ? (
              <button
                type="button"
                class="alert-jump"
                onClick={() => {
                  tab.value =
                    a.id.startsWith("exit:") || a.id.startsWith("marks:") ? "LEDGER" : "EVIDENCE";
                }}
              >
                {a.id.startsWith("exit:") || a.id.startsWith("marks:") ? "Ledger" : "Evidence"}
              </button>
            ) : null}
          </div>
        );
      })}
    </section>
  );
}
