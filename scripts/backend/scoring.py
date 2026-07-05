from __future__ import annotations

import math
import random as _random_mod
from dataclasses import dataclass
from typing import Dict, Iterable, List

from .models import BacktestResult, Recommendation, StockSnapshot
from .rotation import SectorRotationContext, build_sector_rotation_contexts
from .utils import clip as _clip, scale as _scale, symmetric_scale as _symmetric_scale


@dataclass(slots=True)
class FactorWeights:
    market: float
    sector: float
    rotation: float
    overnight: float
    setup_quality: float
    liquidity: float
    risk_penalty: float


DEFAULT_WEIGHTS = FactorWeights(
    market=0.33253109866351094,
    sector=0.13177418694349446,
    rotation=0.14088527134618664,
    overnight=0.23112816206525252,
    setup_quality=0.12256593742346206,
    liquidity=0.04111534355809334,
    risk_penalty=0.15867644662726554,
)

SIGNIFICANT_RETURN_THRESHOLD = 3.0
STRICT_RETURN_THRESHOLD = 5.0
HIGH_CONFIDENCE_SCORE_THRESHOLD = 70.0
MIN_MARKET_BREADTH = 0.65
MIN_TURNOVER_RATE = 8.0
MIN_LIQUIDITY_SCORE = 90.0
MAX_RECOMMENDATION_RISK_SCORE = 20.0
WEAK_MARKET_EXCEPTION_FLOW = 2.0


class ShortTermScorer:
    def __init__(self, weights: FactorWeights | None = None) -> None:
        self.weights = weights or DEFAULT_WEIGHTS

    def score(
        self,
        snapshot: StockSnapshot,
        *,
        sector_contexts: Dict[str, SectorRotationContext] | None = None,
    ) -> Recommendation:
        market = self._market_score(snapshot)
        sector = self._sector_score(snapshot)
        rotation = self._rotation_score(snapshot, sector_contexts or {})
        overnight = self._overnight_score(snapshot, sector_contexts or {})
        setup_quality = self._setup_quality_score(snapshot)
        liquidity = self._liquidity_score(snapshot)
        risk = self._risk_penalty(snapshot)

        base_score = (
            market * self.weights.market
            + sector * self.weights.sector
            + rotation * self.weights.rotation
            + overnight * self.weights.overnight
            + setup_quality * self.weights.setup_quality
            + liquidity * self.weights.liquidity
        )
        positive_weight_sum = (
            self.weights.market
            + self.weights.sector
            + self.weights.rotation
            + self.weights.overnight
            + self.weights.setup_quality
            + self.weights.liquidity
        )
        normalized_score = (base_score / positive_weight_sum) - risk * (self.weights.risk_penalty / positive_weight_sum)
        total_score = _clip(normalized_score * 100, 0.0, 100.0)
        confidence = 1.0 / (1.0 + math.exp(-(total_score - 55.0) / 8.0))

        factor_scores = {
            "market": round(market * 100, 2),
            "sector": round(sector * 100, 2),
            "rotation": round(rotation * 100, 2),
            "overnight": round(overnight * 100, 2),
            "setup_quality": round(setup_quality * 100, 2),
            "liquidity": round(liquidity * 100, 2),
            "risk": round(risk * 100, 2),
        }
        reasons = self._build_reasons(snapshot, factor_scores, sector_contexts or {})

        return Recommendation(
            snapshot=snapshot,
            total_score=round(total_score, 2),
            confidence=round(confidence, 4),
            factor_scores=factor_scores,
            reasons=reasons,
        )

    def rank(
        self,
        snapshots: Iterable[StockSnapshot],
        top_n: int = 1,
        *,
        historical_snapshots: Dict[str, List[StockSnapshot]] | None = None,
        min_market_breadth: float = MIN_MARKET_BREADTH,
        min_top_score: float = HIGH_CONFIDENCE_SCORE_THRESHOLD,
        min_turnover_rate: float = MIN_TURNOVER_RATE,
        min_liquidity_score: float = MIN_LIQUIDITY_SCORE,
        max_risk_score: float | None = MAX_RECOMMENDATION_RISK_SCORE,
    ) -> List[Recommendation]:
        snapshot_list = list(snapshots)
        sector_contexts = build_sector_rotation_contexts(snapshot_list, historical_snapshots=historical_snapshots)
        scored = [self.score(snapshot, sector_contexts=sector_contexts) for snapshot in snapshot_list]
        scored.sort(
            key=lambda item: (
                item.total_score,
                item.factor_scores["sector"] + item.factor_scores["rotation"] + item.factor_scores["overnight"],
                item.factor_scores["liquidity"],
            ),
            reverse=True,
        )
        eligible = [
            item for item in scored
            if item.total_score >= min_top_score
            and self._passes_activity_filter(item, min_turnover_rate, min_liquidity_score)
            and self._passes_risk_filter(item, max_risk_score)
        ]
        top = eligible[:top_n]
        if not top:
            return []
        if top[0].snapshot.market_breadth < min_market_breadth and not self._passes_weak_market_exception(top[0]):
            return []
        return top

    @staticmethod
    def _passes_activity_filter(
        recommendation: Recommendation,
        min_turnover_rate: float,
        min_liquidity_score: float,
    ) -> bool:
        return (
            recommendation.snapshot.turnover_rate >= min_turnover_rate
            or recommendation.factor_scores["liquidity"] >= min_liquidity_score
        )

    @staticmethod
    def _passes_risk_filter(
        recommendation: Recommendation,
        max_risk_score: float | None,
    ) -> bool:
        return max_risk_score is None or recommendation.factor_scores["risk"] <= max_risk_score

    @staticmethod
    def _passes_weak_market_exception(recommendation: Recommendation) -> bool:
        """Allow exceptional candidates through low-breadth rebound conditions."""
        snapshot = recommendation.snapshot
        return (
            recommendation.total_score >= HIGH_CONFIDENCE_SCORE_THRESHOLD
            and recommendation.factor_scores["liquidity"] >= MIN_LIQUIDITY_SCORE
            and snapshot.turnover_rate >= MIN_TURNOVER_RATE
            and snapshot.main_fund_flow_pct >= WEAK_MARKET_EXCEPTION_FLOW
        )

    def backtest(self, grouped_snapshots: Dict[str, List[StockSnapshot]], top_n: int = 1) -> List[BacktestResult]:
        results: List[BacktestResult] = []
        ordered_dates = sorted(grouped_snapshots)
        for index, trade_date in enumerate(ordered_dates):
            snapshots = grouped_snapshots[trade_date]
            prior = {day: grouped_snapshots[day] for day in ordered_dates[:index]}
            picks = self.rank(snapshots, top_n=top_n, historical_snapshots=prior)
            max_returns = [
                value for pick in picks
                if (value := self._primary_forward_return(pick.snapshot)) is not None
            ]
            if not max_returns:
                continue
            next_day_returns = [
                pick.snapshot.next_day_return for pick in picks
                if pick.snapshot.next_day_return is not None
            ]
            five_day_returns = [
                pick.snapshot.future_return_5d for pick in picks
                if pick.snapshot.future_return_5d is not None
            ]
            average_next_day = sum(next_day_returns) / len(next_day_returns) if next_day_returns else 0.0
            average_five_day = sum(five_day_returns) / len(five_day_returns) if five_day_returns else 0.0
            average_max_return = sum(max_returns) / len(max_returns)
            significant_hit_rate = (
                sum(1 for value in max_returns if value >= SIGNIFICANT_RETURN_THRESHOLD) / len(max_returns)
            )
            strict_hit_rate = (
                sum(1 for value in max_returns if value >= STRICT_RETURN_THRESHOLD) / len(max_returns)
            )
            results.append(
                BacktestResult(
                    trade_date=trade_date,
                    picks=picks,
                    average_next_day_return=round(average_next_day, 3),
                    hit_rate=round(significant_hit_rate, 3),
                    average_max_return_1_5d=round(average_max_return, 3),
                    significant_hit_rate=round(significant_hit_rate, 3),
                    strict_hit_rate=round(strict_hit_rate, 3),
                    average_5d_return=round(average_five_day, 3),
                )
            )
        return results

    @staticmethod
    def _primary_forward_return(snapshot: StockSnapshot) -> float | None:
        """Return the forward metric optimised by backtest/calibrate."""
        return snapshot.future_max_return_1_5d

    def _market_score(self, snapshot: StockSnapshot) -> float:
        breadth = _clip(snapshot.market_breadth, 0.0, 1.0)
        regime = _clip(_symmetric_scale(snapshot.index_regime, 1.0), 0.0, 1.0)
        return 0.55 * breadth + 0.45 * regime

    def _sector_score(self, snapshot: StockSnapshot) -> float:
        return _scale(snapshot.board_strength, 30.0, 95.0)

    def _rotation_score(self, snapshot: StockSnapshot, sector_contexts: Dict[str, SectorRotationContext]) -> float:
        context = sector_contexts.get(snapshot.sector)
        if context is None:
            return 0.5
        return context.rotation_score

    def _overnight_score(
        self,
        snapshot: StockSnapshot,
        sector_contexts: Dict[str, SectorRotationContext],
    ) -> float:
        catalyst = _clip(snapshot.catalyst_signal, 0.0, 1.0)
        earnings = _symmetric_scale(snapshot.earnings_signal, 1.0)
        fund_flow = _scale(snapshot.main_fund_flow_pct, -3.0, 8.0)
        notice = _symmetric_scale(snapshot.notice_bias, 1.0)
        sector_tailwind = self._rotation_score(snapshot, sector_contexts)
        return 0.28 * catalyst + 0.18 * earnings + 0.22 * fund_flow + 0.20 * notice + 0.12 * sector_tailwind

    def _setup_quality_score(self, snapshot: StockSnapshot) -> float:
        ret_5d = _scale(snapshot.return_5d, -8.0, 12.0)
        ret_20d = _scale(snapshot.return_20d, -12.0, 24.0)
        stability = 1.0 - _scale(snapshot.intraday_amplitude, 7.0, 16.0)
        stretch_penalty = (
            _scale(snapshot.return_5d, 12.0, 22.0) * 0.26
            + _scale(snapshot.intraday_amplitude, 12.0, 20.0) * 0.14
        )
        score = (
            0.40 * ret_5d
            + 0.36 * ret_20d
            + 0.24 * stability
            - stretch_penalty
        )
        return _clip(score, 0.0, 1.0)

    def _liquidity_score(self, snapshot: StockSnapshot) -> float:
        volume_ratio = _scale(snapshot.volume_ratio, 0.7, 3.0)
        turnover = _scale(snapshot.turnover_rate, 1.5, 18.0)
        fund_flow = _scale(snapshot.main_fund_flow_pct, -3.0, 8.0)
        return 0.35 * volume_ratio + 0.35 * turnover + 0.30 * fund_flow

    def _risk_penalty(self, snapshot: StockSnapshot) -> float:
        st_penalty = 1.0 if snapshot.st_flag else 0.0
        volatility_penalty = _scale(snapshot.volatility_20d, 22.0, 50.0)
        crowded_penalty = _scale(snapshot.turnover_rate, 22.0, 45.0)
        overextension_penalty = _scale(snapshot.return_5d, 15.0, 25.0)
        limit_up_penalty = 1.0 if snapshot.recent_limit_up_days >= 2 else 0.0
        return _clip(
            0.45 * st_penalty
            + 0.20 * volatility_penalty
            + 0.15 * crowded_penalty
            + 0.20 * overextension_penalty
            + 0.25 * limit_up_penalty,
            0.0,
            1.0,
        )

    def _build_reasons(
        self,
        snapshot: StockSnapshot,
        factor_scores: Dict[str, float],
        sector_contexts: Dict[str, SectorRotationContext],
    ) -> List[str]:
        reasons: List[str] = []
        context = sector_contexts.get(snapshot.sector)
        if snapshot.board_strength >= 75:
            reasons.append(f"{snapshot.sector}板块强度高")
        if context is not None:
            phase_reason = {
                "emerging": f"{snapshot.sector}板块可能处于启动期",
                "strengthening": f"{snapshot.sector}板块延续性较好",
                "overheated": f"{snapshot.sector}板块有过热迹象",
                "fading": f"{snapshot.sector}板块可能进入退潮",
            }.get(context.phase)
            if phase_reason:
                reasons.append(phase_reason)
        if snapshot.catalyst_signal >= 0.7:
            reasons.append("隔夜催化较明确")
        if snapshot.return_20d > 6 and snapshot.intraday_amplitude < 9:
            reasons.append("收盘后形态较稳")
        if snapshot.notice_count > 0 and snapshot.notice_bias > 0.15:
            summary = snapshot.notice_summary or "公告偏利好"
            reasons.append(f"公告信号偏正面: {summary}")
        elif snapshot.notice_count > 0 and snapshot.notice_bias < -0.15:
            summary = snapshot.notice_summary or "公告偏利空"
            reasons.append(f"公告存在扰动: {summary}")
        if snapshot.main_fund_flow_pct >= 3:
            reasons.append("主力资金净流入较强")
        if 1.2 <= snapshot.volume_ratio <= 3.2 and snapshot.turnover_rate >= 3:
            reasons.append("成交活跃且短线可交易")
        if snapshot.st_flag:
            reasons.append("风险提示: ST")
        elif snapshot.recent_limit_up_days >= 2:
            reasons.append("风险提示: 近2日连续接近涨停")
        elif snapshot.return_5d >= 15:
            reasons.append("风险提示: 近5日涨幅过热")
        elif factor_scores["risk"] >= 45:
            reasons.append("风险提示: 波动率偏高")
        elif context is not None and context.phase in {"overheated", "fading"}:
            reasons.append("风险提示: 板块轮动环境不友好")
        if not reasons:
            reasons.append("收盘后观察价值一般，次日买入优势不明显")
        return reasons


# ------------------------------------------------------------------
# Weight calibration via random search
# ------------------------------------------------------------------

_POSITIVE_FIELDS = ["market", "sector", "rotation", "overnight", "setup_quality", "liquidity"]


def _evaluate_weights(
    grouped: Dict[str, List[StockSnapshot]],
    weights: FactorWeights,
    top_n: int,
) -> float:
    scorer = ShortTermScorer(weights=weights)
    results = scorer.backtest(grouped, top_n=top_n)
    if not results:
        return -999.0
    avg_max_ret = sum(r.average_max_return_1_5d for r in results) / len(results)
    avg_hit = sum(r.significant_hit_rate for r in results) / len(results)
    avg_strict_hit = sum(r.strict_hit_rate for r in results) / len(results)
    return avg_max_ret + avg_hit * 3.0 + avg_strict_hit * 1.5


def _perturb_weights(base: FactorWeights, rng: _random_mod.Random, scale: float) -> FactorWeights:
    new_vals: dict[str, float] = {}
    for f in _POSITIVE_FIELDS:
        current = getattr(base, f)
        new_vals[f] = max(0.02, current + rng.gauss(0, scale * max(current, 0.05)))
    total = sum(new_vals.values())
    for f in _POSITIVE_FIELDS:
        new_vals[f] = round(new_vals[f] / total, 4)
    risk = base.risk_penalty
    new_vals["risk_penalty"] = max(0.05, round(risk + rng.gauss(0, scale * max(risk, 0.05)), 4))
    return FactorWeights(**new_vals)


def calibrate(
    grouped_snapshots: Dict[str, List[StockSnapshot]],
    top_n: int = 1,
    iterations: int = 300,
    seed: int = 42,
) -> tuple[FactorWeights, dict]:
    """Random-search optimisation of :class:`FactorWeights` against backtest data."""
    rng = _random_mod.Random(seed)
    best_weights = DEFAULT_WEIGHTS
    best_metric = _evaluate_weights(grouped_snapshots, best_weights, top_n)

    for i in range(iterations):
        scale = 0.35 if i < iterations // 2 else 0.12
        candidate = _perturb_weights(best_weights, rng, scale)
        metric = _evaluate_weights(grouped_snapshots, candidate, top_n)
        if metric > best_metric:
            best_metric = metric
            best_weights = candidate

    scorer = ShortTermScorer(weights=best_weights)
    results = scorer.backtest(grouped_snapshots, top_n=top_n)
    avg_max_ret = sum(r.average_max_return_1_5d for r in results) / len(results) if results else 0.0
    avg_hit = sum(r.significant_hit_rate for r in results) / len(results) if results else 0.0
    avg_strict_hit = sum(r.strict_hit_rate for r in results) / len(results) if results else 0.0

    summary = {
        "metric": round(best_metric, 4),
        "average_max_return_1_5d": round(avg_max_ret, 4),
        "significant_hit_rate": round(avg_hit, 4),
        "strict_hit_rate": round(avg_strict_hit, 4),
        "significant_return_threshold": SIGNIFICANT_RETURN_THRESHOLD,
        "strict_return_threshold": STRICT_RETURN_THRESHOLD,
        "iterations": iterations,
        "seed": seed,
    }
    return best_weights, summary
