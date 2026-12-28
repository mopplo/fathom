import { execState, overview } from "../../store";
import { PortfolioStrip } from "../desk/PortfolioStrip";
import { JournalTables } from "../ledger/JournalTables";
import { OrdersBlotter } from "../ledger/OrdersBlotter";
import { PositionsTable } from "../ledger/PositionsTable";

export function LedgerPage() {
  return (
    <div class="ledger">
      <PortfolioStrip overview={overview.value} execState={execState.value} />
      <PositionsTable overview={overview.value} />
      <OrdersBlotter />
      <section class="ov-card">
        <div class="section-h-bar">
          <span>JOURNAL</span>
          <span class="muted">manual PRED decisions and logged fills</span>
        </div>
        <JournalTables />
      </section>
    </div>
  );
}
