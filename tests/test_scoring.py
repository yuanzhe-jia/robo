import unittest

from robo_advisor.models import StockSnapshot
from robo_advisor.scoring import ShortTermScorer


def make_snapshot(**overrides):
    base = {
        "trade_date": "2026-03-16",
        "ticker": "000001",
        "name": "平安银行",
        "sector": "金融",
        "board_strength": 70.0,
        "catalyst_signal": 0.4,
        "earnings_signal": 0.2,
        "return_5d": 3.0,
        "return_20d": 8.0,
        "volume_ratio": 1.5,
        "turnover_rate": 4.5,
        "main_fund_flow_pct": 1.8,
        "market_breadth": 0.62,
        "index_regime": 0.35,
        "st_flag": 0,
        "volatility_20d": 20.0,
        "intraday_amplitude": 5.0,
        "recent_limit_up_days": 0,
        "notice_count": 0,
        "notice_bias": 0.0,
        "notice_summary": "",
        "next_day_return": 1.0,
        "future_return_3d": 2.0,
        "future_return_5d": 2.5,
        "future_max_return_1_5d": 3.5,
        "future_min_return_1_5d": -0.5,
    }
    base.update(overrides)
    return StockSnapshot(**base)


class ScoringTests(unittest.TestCase):
    def test_st_flag_adds_clear_penalty(self):
        scorer = ShortTermScorer()
        healthy = scorer.score(make_snapshot())
        risky = scorer.score(make_snapshot(st_flag=1))
        self.assertLess(risky.total_score, healthy.total_score)
        self.assertGreater(risky.factor_scores["risk"], healthy.factor_scores["risk"])

    def test_rank_prefers_stronger_sector_and_catalyst(self):
        scorer = ShortTermScorer()
        weak = make_snapshot(ticker="000002", board_strength=55.0, catalyst_signal=0.2)
        strong = make_snapshot(ticker="000003", board_strength=95.0, catalyst_signal=0.9,
                               main_fund_flow_pct=8.0, turnover_rate=18.0, volume_ratio=2.8,
                               return_5d=9.0, return_20d=18.0)
        ranked = scorer.rank([weak, strong], top_n=2)
        self.assertEqual(ranked[0].snapshot.ticker, "000003")

    def test_setup_quality_prefers_stable_post_close_shape(self):
        scorer = ShortTermScorer()
        weak = scorer.score(make_snapshot(return_5d=-2.0, return_20d=-5.0, intraday_amplitude=14.0))
        strong = scorer.score(make_snapshot(return_5d=6.0, return_20d=12.0, intraday_amplitude=4.0))
        self.assertGreater(strong.factor_scores["setup_quality"], weak.factor_scores["setup_quality"])

    def test_overextended_five_day_move_adds_risk(self):
        scorer = ShortTermScorer()
        normal = scorer.score(make_snapshot(return_5d=10.0, recent_limit_up_days=0))
        stretched = scorer.score(make_snapshot(return_5d=24.0, recent_limit_up_days=0))
        self.assertGreater(stretched.factor_scores["risk"], normal.factor_scores["risk"])
        self.assertIn("近5日涨幅过热", " ".join(stretched.reasons))

    def test_consecutive_near_limit_up_adds_risk(self):
        scorer = ShortTermScorer()
        normal = scorer.score(make_snapshot(return_5d=14.0, recent_limit_up_days=1))
        stretched = scorer.score(make_snapshot(return_5d=14.0, recent_limit_up_days=2))
        self.assertGreater(stretched.factor_scores["risk"], normal.factor_scores["risk"])
        self.assertIn("近2日连续接近涨停", " ".join(stretched.reasons))


class CircuitBreakerTests(unittest.TestCase):
    def test_circuit_breaker_suppresses_weak_market(self):
        scorer = ShortTermScorer()
        weak_snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.15, index_regime=-0.8,
                          board_strength=30, catalyst_signal=0.1, return_5d=-6.0,
                          return_20d=-12.0, main_fund_flow_pct=-3.0),
            make_snapshot(ticker="000002", market_breadth=0.15, index_regime=-0.8,
                          board_strength=25, catalyst_signal=0.05, return_5d=-8.0,
                          return_20d=-15.0, main_fund_flow_pct=-4.0),
        ]
        result = scorer.rank(weak_snapshots, top_n=2)
        self.assertEqual(result, [])

    def test_no_circuit_breaker_when_strong_stock_exists(self):
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.55, index_regime=0.2,
                          board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                          return_20d=22.0, main_fund_flow_pct=10.0, earnings_signal=1.0,
                          turnover_rate=22.0, volume_ratio=3.0),
        ]
        result = scorer.rank(snapshots, top_n=1)
        self.assertEqual(len(result), 1)

    def test_low_breadth_allows_exceptional_liquid_candidate(self):
        """Low breadth can pass when the top candidate is unusually strong."""
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.15, index_regime=0.2,
                          board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                          return_20d=22.0, main_fund_flow_pct=10.0, earnings_signal=1.0,
                          turnover_rate=22.0, volume_ratio=3.0),
        ]
        result = scorer.rank(snapshots, top_n=1)
        self.assertEqual(len(result), 1)

    def test_low_breadth_suppresses_non_exceptional_candidate(self):
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.15, index_regime=0.2,
                          board_strength=92, catalyst_signal=0.95, return_5d=8.0,
                          return_20d=18.0, main_fund_flow_pct=6.0, earnings_signal=0.8,
                          turnover_rate=12.0, volume_ratio=2.0),
        ]
        result = scorer.rank(snapshots, top_n=1)
        self.assertEqual(result, [])

    def test_circuit_breaker_triggers_on_low_score_alone(self):
        """OR semantics: low top score alone suppresses even in a healthy market."""
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.75, index_regime=0.5,
                          board_strength=25, catalyst_signal=0.1, return_5d=-5.0,
                          return_20d=-8.0, main_fund_flow_pct=-2.0, st_flag=1),
        ]
        result = scorer.rank(snapshots, top_n=1)
        self.assertEqual(result, [])

    def test_circuit_breaker_respects_custom_thresholds(self):
        scorer = ShortTermScorer()
        snapshots = [make_snapshot(market_breadth=0.60, index_regime=0.1,
                                   board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                                   return_20d=22.0, main_fund_flow_pct=10.0,
                                   turnover_rate=22.0, volume_ratio=3.0)]
        with_default = scorer.rank(snapshots, top_n=1)
        self.assertGreater(len(with_default), 0)
        strict = scorer.rank(snapshots, top_n=1, min_top_score=90.0)
        self.assertEqual(strict, [])

    def test_low_activity_candidate_is_filtered(self):
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.75, index_regime=0.5,
                          board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                          return_20d=22.0, main_fund_flow_pct=1.0, earnings_signal=1.0,
                          turnover_rate=4.0, volume_ratio=1.0),
        ]
        self.assertEqual(scorer.rank(snapshots, top_n=1), [])

    def test_low_score_candidate_is_filtered_even_when_active(self):
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.75, index_regime=0.5,
                          board_strength=55.0, catalyst_signal=0.4, return_5d=3.0,
                          return_20d=8.0, main_fund_flow_pct=4.0,
                          turnover_rate=12.0, volume_ratio=2.0),
        ]
        self.assertEqual(scorer.rank(snapshots, top_n=1), [])

    def test_high_risk_candidate_is_filtered_even_with_high_score(self):
        scorer = ShortTermScorer()
        snapshots = [
            make_snapshot(ticker="000001", market_breadth=0.75, index_regime=0.5,
                          board_strength=100, catalyst_signal=1.0, return_5d=13.0,
                          return_20d=22.0, main_fund_flow_pct=10.0, earnings_signal=1.0,
                          turnover_rate=22.0, volume_ratio=3.0, recent_limit_up_days=2),
        ]
        self.assertEqual(scorer.rank(snapshots, top_n=1), [])


class CalibrateTests(unittest.TestCase):
    def test_backtest_uses_forward_max_return_for_primary_hit_rate(self):
        scorer = ShortTermScorer()
        grouped = {
            "2026-03-16": [
                make_snapshot(ticker="000001", future_max_return_1_5d=4.0, next_day_return=-1.0,
                              board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                              return_20d=22.0, main_fund_flow_pct=10.0,
                              turnover_rate=22.0, volume_ratio=3.0),
                make_snapshot(ticker="002415", future_max_return_1_5d=-0.5, board_strength=30, catalyst_signal=0.1),
            ],
            "2026-03-17": [
                make_snapshot(ticker="000001", future_max_return_1_5d=1.0, next_day_return=0.5,
                              board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                              return_20d=22.0, main_fund_flow_pct=10.0,
                              turnover_rate=22.0, volume_ratio=3.0),
            ],
        }
        results = scorer.backtest(grouped, top_n=1)
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0].significant_hit_rate, 1.0)
        self.assertEqual(results[0].hit_rate, 1.0)
        self.assertEqual(results[0].average_max_return_1_5d, 4.0)

    def test_calibrate_returns_weights_and_summary(self):
        from robo_advisor.scoring import calibrate

        snapshots = [
            make_snapshot(trade_date="2026-03-16", ticker="000001", next_day_return=1.5,
                          board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                          return_20d=22.0, main_fund_flow_pct=10.0,
                          turnover_rate=22.0, volume_ratio=3.0),
            make_snapshot(trade_date="2026-03-16", ticker="002415", next_day_return=-0.8,
                          board_strength=55, catalyst_signal=0.2),
            make_snapshot(trade_date="2026-03-17", ticker="000001", next_day_return=0.5,
                          board_strength=100, catalyst_signal=1.0, return_5d=10.0,
                          return_20d=22.0, main_fund_flow_pct=10.0,
                          turnover_rate=22.0, volume_ratio=3.0),
            make_snapshot(trade_date="2026-03-17", ticker="002415", next_day_return=2.0,
                          board_strength=90, catalyst_signal=0.9, main_fund_flow_pct=5.0),
        ]
        from robo_advisor.io import group_by_trade_date
        grouped = group_by_trade_date(snapshots)

        weights, summary = calibrate(grouped, top_n=1, iterations=20, seed=1)
        self.assertIn("metric", summary)
        self.assertIn("average_max_return_1_5d", summary)
        self.assertIn("significant_hit_rate", summary)
        self.assertIn("strict_hit_rate", summary)
        self.assertGreater(weights.market, 0)
        self.assertGreater(weights.risk_penalty, 0)


if __name__ == "__main__":
    unittest.main()
