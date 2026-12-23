import type { BoardItem, ChainResponse, ExecResponse, OverviewResponse } from "../api";
import { ActionAlerts } from "./desk/ActionAlerts";
import { AiEvidenceGrid } from "./desk/AiEvidenceGrid";
import { PortfolioStrip } from "./desk/PortfolioStrip";
import { RiskAndPromotion } from "./desk/RiskAndPromotion";

export function Overview({
  overview,
  chain,
  execState,
}: {
  overview: OverviewResponse | null;
  boardItems?: BoardItem[];
  chain: ChainResponse | null;
  execState: ExecResponse | null;
}) {
  return (
    <div class="overview desk-overview">
      <ActionAlerts alerts={overview?.alerts ?? []} />
      <PortfolioStrip overview={overview} execState={execState} />
      <AiEvidenceGrid overview={overview} chain={chain} />
      <RiskAndPromotion overview={overview} />
    </div>
  );
}
