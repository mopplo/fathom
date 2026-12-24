from __future__ import annotations

import hashlib
import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Promotion:
    min_samples: int
    min_edge_after_cost: float
    max_drawdown_pct: float


@dataclass(frozen=True)
class StrategySpec:
    name: str
    lane: str
    cadence_seconds: int
    sleeve_usd: float
    control: str
    params: dict
    promotion: Promotion
    version: str


def params_version(params: dict) -> str:
    payload = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def config_path() -> Path:
    override = os.environ.get("FATHOM_STRATEGIES")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "config" / "strategies.toml"
        if candidate.exists():
            return candidate
    return Path("config/strategies.toml")


def load_specs(path: Path | None = None) -> dict[str, StrategySpec]:
    raw = tomllib.loads((path or config_path()).read_text(encoding="utf-8"))
    specs: dict[str, StrategySpec] = {}
    for name, body in raw.items():
        if not isinstance(body, dict) or "lane" not in body:
            continue
        params = dict(body.get("params") or {})
        promo = body.get("promotion") or {}
        spec = StrategySpec(
            name=name,
            lane=str(body["lane"]),
            cadence_seconds=int(body.get("cadence_seconds") or 3600),
            sleeve_usd=float(body.get("sleeve_usd") or 0),
            control=str(body.get("control") or name),
            params=params,
            promotion=Promotion(
                min_samples=int(promo.get("min_samples") or 0),
                min_edge_after_cost=float(promo.get("min_edge_after_cost") or 0),
                max_drawdown_pct=float(promo.get("max_drawdown_pct") or 100),
            ),
            version=params_version(params),
        )
        specs[name] = spec
        specs[spec.control] = spec
    return specs


def find_spec(name: str) -> StrategySpec | None:
    return load_specs().get(name)


def version_for(name: str, fallback: str = "v0.1.0") -> str:
    spec = find_spec(name)
    return spec.version if spec else fallback


def lane_for(name: str, fallback: str = "PRED") -> str:
    spec = find_spec(name)
    return spec.lane if spec else fallback


def promotion_ok(report: dict, promotion: Promotion) -> tuple[bool, str]:
    trades = int(report.get("trades") or 0)
    if trades < promotion.min_samples:
        return False, f"insufficient_samples:{trades}<{promotion.min_samples}"
    edge = report.get("edge_after_cost")
    if edge is not None and float(edge) < promotion.min_edge_after_cost:
        return False, "edge_after_cost"
    # Beating buy-and-hold in a falling market by sitting in cash is not an edge.
    pnl = report.get("pnl")
    if pnl is not None and float(pnl) <= 0:
        return False, "negative_pnl"
    excess = report.get("excess_pnl")
    if excess is not None and float(excess) <= 0:
        return False, "no_excess_vs_benchmark"
    drawdown_pct = float(report.get("max_drawdown") or 0) * 100
    if drawdown_pct > promotion.max_drawdown_pct:
        return False, "max_drawdown"
    return True, "ok"
