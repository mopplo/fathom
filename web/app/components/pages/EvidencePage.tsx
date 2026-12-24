import { useEffect, useState } from "preact/hooks";
import { api, type BacktestRun, type EvidenceResponse } from "../../api";
import { chain, overview } from "../../store";
import { ChainEvidence } from "../evidence/ChainEvidence";
import { CryptoEvidence } from "../evidence/CryptoEvidence";
import { PredEvidence } from "../evidence/PredEvidence";

const PRED_GATE_STRATEGY = "pred_edge_paper";
const DEFAULT_PRED_MIN_SAMPLES = 100;

export function EvidencePage() {
  const [evidence, setEvidence] = useState<EvidenceResponse | null>(null);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [runs, setRuns] = useState<BacktestRun[]>([]);
  const [runsError, setRunsError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .evidence()
      .then((res) => {
        if (!alive) return;
        setEvidence(res);
        setEvidenceError(res.error ?? null);
      })
      .catch((e) => alive && setEvidenceError(e instanceof Error ? e.message : String(e)));
    api
      .backtests()
      .then((res) => {
        if (!alive) return;
        setRuns(res.runs);
        setRunsError(res.error ?? null);
      })
      .catch((e) => alive && setRunsError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, []);

  const minSamples =
    overview.value?.promotion?.find((p) => p.strategy === PRED_GATE_STRATEGY)?.min_samples ??
    DEFAULT_PRED_MIN_SAMPLES;

  return (
    <div class="evidence">
      <PredEvidence
        overview={overview.value}
        evidence={evidence}
        evidenceError={evidenceError}
        minSamples={minSamples}
      />
      <CryptoEvidence overview={overview.value} runs={runs} runsError={runsError} />
      <ChainEvidence overview={overview.value} chain={chain.value} />
    </div>
  );
}
