from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(slots=True)
class StockSnapshot:
    trade_date: str
    ticker: str
    name: str
    sector: str
    board_strength: float
    catalyst_signal: float
    earnings_signal: float
    return_5d: float
    return_20d: float
    volume_ratio: float
    turnover_rate: float
    main_fund_flow_pct: float
    market_breadth: float
    index_regime: float
    st_flag: int
    volatility_20d: float
    intraday_amplitude: float = 0.0
    recent_limit_up_days: int = 0
    notice_count: int = 0
    notice_bias: float = 0.0
    notice_summary: str = ""
    next_day_return: Optional[float] = None
    future_return_3d: Optional[float] = None
    future_return_5d: Optional[float] = None
    future_max_return_1_5d: Optional[float] = None
    future_min_return_1_5d: Optional[float] = None


@dataclass(slots=True)
class Recommendation:
    snapshot: StockSnapshot
    total_score: float
    confidence: float
    factor_scores: Dict[str, float]
    reasons: List[str]


@dataclass(slots=True)
class BacktestResult:
    trade_date: str
    picks: List[Recommendation]
    average_next_day_return: float
    hit_rate: float
    average_max_return_1_5d: float = 0.0
    significant_hit_rate: float = 0.0
    strict_hit_rate: float = 0.0
    average_5d_return: float = 0.0


@dataclass(slots=True)
class LiveSnapshotBatch:
    provider: str
    target_date: str
    feature_trade_date: str
    snapshots: List[StockSnapshot]
    warnings: List[str]
    historical_snapshots: Optional[Dict[str, List[StockSnapshot]]] = None
