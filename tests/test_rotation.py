import unittest

from robo_advisor.models import StockSnapshot
from robo_advisor.rotation import build_sector_rotation_contexts
from robo_advisor.scoring import ShortTermScorer


def make_snapshot(**overrides):
    base = {
        "trade_date": "2026-03-16",
        "ticker": "000001",
        "name": "样例股",
        "sector": "算力",
        "board_strength": 80.0,
        "catalyst_signal": 0.5,
        "earnings_signal": 0.1,
        "return_5d": 6.0,
        "return_20d": 14.0,
        "volume_ratio": 1.6,
        "turnover_rate": 6.0,
        "main_fund_flow_pct": 2.5,
        "market_breadth": 0.7,
        "index_regime": 0.4,
        "st_flag": 0,
        "volatility_20d": 22.0,
        "intraday_amplitude": 6.0,
        "notice_count": 0,
        "notice_bias": 0.0,
        "notice_summary": "",
        "next_day_return": None,
    }
    base.update(overrides)
    return StockSnapshot(**base)


class RotationTests(unittest.TestCase):
    def test_detects_fading_and_overheated_sector(self):
        current = [
            make_snapshot(ticker="600678", sector="小金属", board_strength=76, return_5d=12.4, turnover_rate=23.5, volatility_20d=42.0, main_fund_flow_pct=4.6),
            make_snapshot(ticker="000977", sector="算力", board_strength=92, return_5d=9.1, turnover_rate=11.4, volatility_20d=29.0, main_fund_flow_pct=5.1),
            make_snapshot(ticker="002415", sector="算力", board_strength=90, return_5d=7.2, turnover_rate=8.0, volatility_20d=24.0, main_fund_flow_pct=4.5),
        ]
        history = {
            "2026-03-12": [
                make_snapshot(trade_date="2026-03-12", ticker="600679", sector="小金属", board_strength=84, return_5d=8.0, turnover_rate=14.0, volatility_20d=31.0, main_fund_flow_pct=3.2),
                make_snapshot(trade_date="2026-03-12", ticker="002415", sector="算力", board_strength=82, return_5d=4.0, turnover_rate=5.0, volatility_20d=20.0, main_fund_flow_pct=2.0),
            ],
            "2026-03-13": [
                make_snapshot(trade_date="2026-03-13", ticker="002415", sector="算力", board_strength=87, return_5d=6.0, turnover_rate=6.5, volatility_20d=22.0, main_fund_flow_pct=3.2),
            ],
        }
        contexts = build_sector_rotation_contexts(current, history)
        self.assertEqual(contexts["小金属"].phase, "fading")
        self.assertIn(contexts["算力"].phase, {"emerging", "strengthening"})

    def test_rotation_penalizes_fading_sector_in_rank(self):
        scorer = ShortTermScorer()
        fading = make_snapshot(ticker="600678", name="四川金顶", sector="小金属", board_strength=76,
                               catalyst_signal=0.74, return_5d=12.4, return_20d=18.0,
                               turnover_rate=23.5, volume_ratio=3.0, volatility_20d=42.0,
                               main_fund_flow_pct=4.6)
        strong = make_snapshot(ticker="002415", name="海康威视", sector="算力", board_strength=95,
                               catalyst_signal=1.0, return_5d=9.0, return_20d=22.0,
                               turnover_rate=18.0, volume_ratio=3.0, volatility_20d=24.0,
                               main_fund_flow_pct=8.0)
        history = {
            "2026-03-12": [
                make_snapshot(trade_date="2026-03-12", ticker="600679", sector="小金属", board_strength=84, return_5d=8.0, turnover_rate=14.0, volatility_20d=31.0, main_fund_flow_pct=3.2),
                make_snapshot(trade_date="2026-03-12", ticker="002416", sector="算力", board_strength=82, return_5d=4.0, turnover_rate=5.0, volatility_20d=20.0, main_fund_flow_pct=2.0),
            ],
            "2026-03-13": [
                make_snapshot(trade_date="2026-03-13", ticker="002417", sector="算力", board_strength=87, return_5d=6.0, turnover_rate=6.5, volatility_20d=22.0, main_fund_flow_pct=3.2),
            ],
        }
        ranked = scorer.rank([fading, strong], top_n=2, historical_snapshots=history, min_top_score=0.0)
        self.assertEqual(ranked[0].snapshot.ticker, "002415")
        self.assertIn("轮动", "".join(ranked[1].reasons))


if __name__ == "__main__":
    unittest.main()
