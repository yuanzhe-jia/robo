from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
from typing import Dict, Iterable, List

from .models import StockSnapshot
from .utils import clip as _clip, scale as _scale


@dataclass(slots=True)
class SectorRotationContext:
    sector: str
    rotation_score: float
    phase: str
    strength: float
    breadth: float
    delta_strength_1d: float
    delta_strength_2d: float
    flow_strength: float
    overheating: float
    fading: float


def build_sector_rotation_contexts(
    current_snapshots: Iterable[StockSnapshot],
    historical_snapshots: Dict[str, List[StockSnapshot]] | None = None,
) -> Dict[str, SectorRotationContext]:
    current_list = list(current_snapshots)
    grouped_current = _group_by_sector(current_list)
    historical_snapshots = historical_snapshots or {}
    ordered_history_dates = sorted(historical_snapshots)

    sector_histories: dict[str, list[dict]] = {}
    for trade_date in ordered_history_dates:
        grouped = _group_by_sector(historical_snapshots[trade_date])
        for sector, snapshots in grouped.items():
            sector_histories.setdefault(sector, []).append(_sector_aggregate(sector, snapshots))

    contexts: dict[str, SectorRotationContext] = {}
    for sector, snapshots in grouped_current.items():
        current = _sector_aggregate(sector, snapshots)
        history = sector_histories.get(sector, [])
        prev = history[-1] if len(history) >= 1 else None
        prev2 = history[-2] if len(history) >= 2 else None

        delta_1 = current["strength"] - prev["strength"] if prev else 0.0
        delta_2 = current["strength"] - prev2["strength"] if prev2 else delta_1

        continuation = (
            0.26 * _scale(current["strength"], 52.0, 95.0)
            + 0.18 * _scale(delta_1, -6.0, 8.0)
            + 0.12 * _scale(delta_2, -8.0, 10.0)
            + 0.22 * current["breadth"]
            + 0.22 * _scale(current["flow"], -1.0, 5.0)
        )
        overheating = (
            0.45 * _scale(current["return_5d"], 8.0, 18.0)
            + 0.30 * _scale(current["turnover"], 10.0, 22.0)
            + 0.25 * _scale(current["volatility"], 24.0, 42.0)
        )
        fading = (
            0.45 * _scale(-delta_1, 0.0, 8.0)
            + 0.20 * _scale(0.5 - current["breadth"], 0.0, 0.35)
            + 0.20 * _scale(-current["flow"], 0.0, 4.0)
            + 0.15 * _scale(current["strength"], 75.0, 95.0)
        )
        rotation_score = _clip(continuation - 0.55 * overheating - 0.55 * fading + 0.18, 0.0, 1.0)
        phase = _infer_phase(
            rotation_score=rotation_score,
            delta_1=delta_1,
            breadth=current["breadth"],
            overheating=overheating,
            fading=fading,
            strength=current["strength"],
        )

        contexts[sector] = SectorRotationContext(
            sector=sector,
            rotation_score=round(rotation_score, 4),
            phase=phase,
            strength=round(current["strength"], 3),
            breadth=round(current["breadth"], 4),
            delta_strength_1d=round(delta_1, 3),
            delta_strength_2d=round(delta_2, 3),
            flow_strength=round(current["flow"], 3),
            overheating=round(overheating, 4),
            fading=round(fading, 4),
        )
    return contexts


def _group_by_sector(snapshots: Iterable[StockSnapshot]) -> dict[str, list[StockSnapshot]]:
    grouped: dict[str, list[StockSnapshot]] = {}
    for snapshot in snapshots:
        grouped.setdefault(snapshot.sector, []).append(snapshot)
    return grouped


def _sector_aggregate(sector: str, snapshots: list[StockSnapshot]) -> dict:
    return {
        "sector": sector,
        "strength": mean(snapshot.board_strength for snapshot in snapshots),
        "breadth": sum(1 for snapshot in snapshots if snapshot.return_5d > 0 or snapshot.main_fund_flow_pct > 0) / len(snapshots),
        "flow": mean(snapshot.main_fund_flow_pct for snapshot in snapshots),
        "turnover": mean(snapshot.turnover_rate for snapshot in snapshots),
        "volatility": mean(snapshot.volatility_20d for snapshot in snapshots),
        "return_5d": mean(snapshot.return_5d for snapshot in snapshots),
    }


def _infer_phase(
    *,
    rotation_score: float,
    delta_1: float,
    breadth: float,
    overheating: float,
    fading: float,
    strength: float,
) -> str:
    if fading >= 0.45 and delta_1 < -1.5:
        return "fading"
    if overheating >= 0.5 and strength >= 70:
        return "overheated"
    if rotation_score >= 0.68 and delta_1 > 1.0 and breadth >= 0.55:
        return "emerging"
    if rotation_score >= 0.56 and breadth >= 0.5:
        return "strengthening"
    return "neutral"
