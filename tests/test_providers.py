import tempfile
import unittest
from pathlib import Path

from robo_advisor.trading_calendar import AshareTradingCalendar
from robo_advisor.notices import LLMNoticeInsight
from robo_advisor.providers import TushareApiError, TushareLiveDataProvider


class FakeNoticeJudge:
    def judge(self, focus_notices):
        return {
            "002415": LLMNoticeInsight(
                ticker="002415",
                bias=0.95,
                earnings_signal=0.7,
                summary="大订单与业绩预增",
                confidence=0.9,
            )
        }


class FakeTushareApi:
    """Mimics the tushare pro_api interface with canned data."""

    def daily(self, trade_date="", ts_code="", **kwargs):
        specific = {
            "20260317": [
                {
                    "ts_code": "000001.SZ",
                    "trade_date": "20260317",
                    "open": 11.8,
                    "high": 12.2,
                    "low": 11.7,
                    "close": 12.0,
                    "pre_close": 11.8,
                    "change": 0.2,
                    "pct_chg": 1.69,
                    "vol": 800000.0,
                    "amount": 96000.0,
                },
                {
                    "ts_code": "002415.SZ",
                    "trade_date": "20260317",
                    "open": 155.0,
                    "high": 165.0,
                    "low": 153.5,
                    "close": 160.0,
                    "pre_close": 152.5,
                    "change": 7.5,
                    "pct_chg": 4.92,
                    "vol": 250000.0,
                    "amount": 400000.0,
                },
            ],
            "20260316": [
                {"ts_code": "000001.SZ", "close": 11.9, "pct_chg": 3.0,
                 "high": 12.0, "low": 11.7, "pre_close": 11.6, "amount": 85000.0},
                {"ts_code": "002415.SZ", "close": 155.0, "pct_chg": -0.5,
                 "high": 156.0, "low": 153.0, "pre_close": 155.5, "amount": 280000.0},
            ],
            "20260310": [
                {"ts_code": "000001.SZ", "close": 11.5, "pct_chg": 0.4,
                 "high": 11.7, "low": 11.3, "pre_close": 11.4, "amount": 80000.0},
                {"ts_code": "002415.SZ", "close": 142.0, "pct_chg": 1.2,
                 "high": 144.0, "low": 140.0, "pre_close": 141.0, "amount": 300000.0},
            ],
            "20260209": [
                {"ts_code": "000001.SZ", "close": 11.0, "pct_chg": -0.3,
                 "high": 11.2, "low": 10.8, "pre_close": 11.1, "amount": 70000.0},
                {"ts_code": "002415.SZ", "close": 130.0, "pct_chg": 0.8,
                 "high": 132.0, "low": 128.0, "pre_close": 129.0, "amount": 250000.0},
            ],
        }
        if trade_date in specific:
            return specific[trade_date]
        return [
            {"ts_code": "000001.SZ", "close": 11.5, "pct_chg": 0.5,
             "high": 11.7, "low": 11.3, "pre_close": 11.4, "amount": 80000.0},
            {"ts_code": "002415.SZ", "close": 148.0, "pct_chg": 1.0,
             "high": 150.0, "low": 146.0, "pre_close": 147.0, "amount": 300000.0},
        ]

    def daily_basic(self, trade_date="", fields="", **kwargs):
        return [
            {"ts_code": "000001.SZ", "volume_ratio": 1.1, "turnover_rate": 1.8, "turnover_rate_f": 1.8},
            {"ts_code": "002415.SZ", "volume_ratio": 3.0, "turnover_rate": 22.0, "turnover_rate_f": 22.0},
        ]

    def stock_basic(self, exchange="", list_status="L", fields="", **kwargs):
        return [
            {"ts_code": "000001.SZ", "name": "平安银行", "industry": "银行"},
            {"ts_code": "002415.SZ", "name": "海康威视", "industry": "安防"},
        ]

    def moneyflow(self, trade_date="", **kwargs):
        return [
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260317",
                "buy_sm_amount": 200.0,
                "sell_sm_amount": 180.0,
                "buy_md_amount": 350.0,
                "sell_md_amount": 320.0,
                "buy_lg_amount": 600.0,
                "sell_lg_amount": 520.0,
                "buy_elg_amount": 300.0,
                "sell_elg_amount": 280.0,
            },
            {
                "ts_code": "002415.SZ",
                "trade_date": "20260317",
                "buy_sm_amount": 400.0,
                "sell_sm_amount": 350.0,
                "buy_md_amount": 700.0,
                "sell_md_amount": 600.0,
                "buy_lg_amount": 1500.0,
                "sell_lg_amount": 900.0,
                "buy_elg_amount": 1200.0,
                "sell_elg_amount": 500.0,
            },
        ]

    def anns_d(self, ann_date="", **kwargs):
        return [
            {
                "ts_code": "000001.SZ",
                "name": "平安银行",
                "title": "关于股东减持计划的公告",
                "ann_date": "20260317",
            },
            {
                "ts_code": "002415.SZ",
                "name": "海康威视",
                "title": "关于签订重大订单暨业绩预增的公告",
                "ann_date": "20260317",
            },
        ]

    def trade_cal(self, exchange="SSE", start_date="", end_date="", **kwargs):
        from datetime import date, timedelta
        s = date(int(start_date[:4]), int(start_date[4:6]), int(start_date[6:8]))
        e = date(int(end_date[:4]), int(end_date[4:6]), int(end_date[6:8]))
        records = []
        current = s
        while current <= e:
            records.append({
                "exchange": "SSE",
                "cal_date": current.strftime("%Y%m%d"),
                "is_open": 1 if current.weekday() < 5 else 0,
            })
            current += timedelta(days=1)
        return records


def _populate_cache(cache_dir: Path, dates: list[str], fake_api: FakeTushareApi) -> None:
    """Write daily/basic/moneyflow/stock_basic caches for *dates*."""
    from robo_advisor.cache import save_json_cache

    save_json_cache("stock_basic", fake_api.stock_basic(), cache_dir=cache_dir)
    for ds in dates:
        save_json_cache(f"daily_{ds}", fake_api.daily(trade_date=ds), cache_dir=cache_dir)
        save_json_cache(f"basic_{ds}", fake_api.daily_basic(trade_date=ds), cache_dir=cache_dir)
        save_json_cache(f"moneyflow_{ds}", fake_api.moneyflow(trade_date=ds), cache_dir=cache_dir)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._cache_dir = Path(self._tmpdir)

    def tearDown(self):
        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _make_provider(self, notice_judge=None):
        return TushareLiveDataProvider(
            ts_api=FakeTushareApi(),
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            notice_judge=notice_judge,
        )

    def test_live_batch_uses_previous_trading_day(self):
        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        self.assertEqual(batch.feature_trade_date, "2026-03-17")
        self.assertEqual(batch.provider, "tushare")
        self.assertEqual(len(batch.snapshots), 2)
        best = max(batch.snapshots, key=lambda item: item.catalyst_signal)
        self.assertEqual(best.ticker, "002415")
        self.assertEqual(batch.snapshots[0].trade_date, "2026-03-17")
        best_snapshot = next(item for item in batch.snapshots if item.ticker == "002415")
        self.assertGreater(best_snapshot.notice_bias, 0)
        self.assertGreater(best_snapshot.earnings_signal, 0)
        self.assertGreater(best_snapshot.notice_count, 0)

    def test_target_date_must_match_next_trading_day(self):
        provider = self._make_provider()
        with self.assertRaises(TushareApiError):
            provider.build_batch_for_target_date("2026-03-17", as_of_date="2026-03-17")

    def test_provider_can_merge_llm_notice_judgment(self):
        provider = self._make_provider(notice_judge=FakeNoticeJudge())
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        target = next(item for item in batch.snapshots if item.ticker == "002415")
        self.assertIn("大订单", target.notice_summary)
        self.assertGreater(target.notice_bias, 0.82)

    def test_return_5d_and_20d_computed_from_historical(self):
        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        bank = next(s for s in batch.snapshots if s.ticker == "000001")
        self.assertAlmostEqual(bank.return_5d, (12.0 - 11.5) / 11.5 * 100, places=2)
        self.assertAlmostEqual(bank.return_20d, (12.0 - 11.0) / 11.0 * 100, places=2)

    def test_main_fund_flow_pct(self):
        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        telecom = next(s for s in batch.snapshots if s.ticker == "002415")
        self.assertGreater(telecom.main_fund_flow_pct, 0)

    def test_volatility_20d_uses_real_history(self):
        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        bank = next(s for s in batch.snapshots if s.ticker == "000001")
        self.assertGreater(bank.volatility_20d, 0)
        telecom = next(s for s in batch.snapshots if s.ticker == "002415")
        self.assertGreater(telecom.volatility_20d, bank.volatility_20d)

    def test_stock_basic_is_cached(self):
        provider = self._make_provider()
        provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        cache_file = self._cache_dir / "stock_basic.json"
        self.assertTrue(cache_file.exists())

    def test_historical_snapshots_populated_for_rotation(self):
        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        self.assertIsNotNone(batch.historical_snapshots)
        self.assertEqual(len(batch.historical_snapshots), 2)
        dates = sorted(batch.historical_snapshots)
        self.assertEqual(dates[0], "2026-03-13")
        self.assertEqual(dates[1], "2026-03-16")
        for d in dates:
            snaps = batch.historical_snapshots[d]
            self.assertEqual(len(snaps), 2)
            sectors = {s.sector for s in snaps}
            self.assertTrue(len(sectors) > 0)
            for s in snaps:
                self.assertGreater(s.board_strength, 0)

    def test_rotation_context_works_in_live_mode(self):
        from robo_advisor.rotation import build_sector_rotation_contexts

        provider = self._make_provider()
        batch = provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        contexts = build_sector_rotation_contexts(
            batch.snapshots, historical_snapshots=batch.historical_snapshots,
        )
        self.assertGreater(len(contexts), 0)
        for sector, ctx in contexts.items():
            self.assertIn(ctx.phase, {"emerging", "strengthening", "overheated", "fading", "neutral"})
        has_nonzero_delta = any(ctx.delta_strength_1d != 0.0 for ctx in contexts.values())
        self.assertTrue(has_nonzero_delta, "historical data should produce nonzero delta_strength_1d")

    def test_current_day_data_cached_after_build(self):
        provider = self._make_provider()
        provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        for prefix in ("daily_", "basic_", "moneyflow_"):
            path = self._cache_dir / f"{prefix}20260317.json"
            self.assertTrue(path.exists(), f"{path.name} should be cached")

    def test_build_history_from_cache_returns_grouped_snapshots(self):
        dates = ["20260310", "20260316", "20260317"]
        _populate_cache(self._cache_dir, dates, FakeTushareApi())
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        grouped = provider.build_history_from_cache(min_dates=3)
        self.assertEqual(len(grouped), 3)
        for iso_date, snaps in grouped.items():
            self.assertEqual(len(snaps), 2)
            tickers = {s.ticker for s in snaps}
            self.assertEqual(tickers, {"000001", "002415"})

    def test_build_history_from_cache_fills_next_day_return(self):
        dates = ["20260310", "20260316", "20260317"]
        _populate_cache(self._cache_dir, dates, FakeTushareApi())
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        grouped = provider.build_history_from_cache(min_dates=3)
        first_date = sorted(grouped)[0]
        bank = next(s for s in grouped[first_date] if s.ticker == "000001")
        self.assertIsNotNone(bank.next_day_return, "next_day_return should be filled from next date's close")
        last_date = sorted(grouped)[-1]
        bank_last = next(s for s in grouped[last_date] if s.ticker == "000001")
        self.assertIsNone(bank_last.next_day_return, "last date has no next-day data")
        self.assertIsNone(bank_last.future_max_return_1_5d, "last date has no forward window")

    def test_build_history_from_cache_fills_forward_window_returns(self):
        dates = ["20260310", "20260311", "20260312", "20260313", "20260316", "20260317"]
        _populate_cache(self._cache_dir, dates, FakeTushareApi())
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        grouped = provider.build_history_from_cache(min_dates=3)
        first_date = sorted(grouped)[0]
        bank = next(s for s in grouped[first_date] if s.ticker == "000001")
        expected_1d = 0.0
        expected_5d = (12.0 - 11.5) / 11.5 * 100
        self.assertAlmostEqual(bank.next_day_return, expected_1d, places=3)
        self.assertAlmostEqual(bank.future_return_3d, 0.0, places=3)
        self.assertAlmostEqual(bank.future_return_5d, expected_5d, places=3)
        self.assertAlmostEqual(bank.future_max_return_1_5d, expected_5d, places=3)
        self.assertAlmostEqual(bank.future_min_return_1_5d, 0.0, places=3)

    def test_trailing_near_limit_up_days(self):
        self.assertEqual(TushareLiveDataProvider._trailing_near_limit_up_days([1.0, 8.5, 9.1]), 2)
        self.assertEqual(TushareLiveDataProvider._trailing_near_limit_up_days([8.5, 7.9, 9.1]), 1)
        self.assertEqual(TushareLiveDataProvider._trailing_near_limit_up_days([8.5, 7.9]), 0)

    def test_build_history_from_cache_raises_on_insufficient_data(self):
        from robo_advisor.cache import save_json_cache
        save_json_cache("stock_basic", FakeTushareApi().stock_basic(), cache_dir=self._cache_dir)
        save_json_cache("daily_20260317", FakeTushareApi().daily(trade_date="20260317"), cache_dir=self._cache_dir)
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        with self.assertRaises(TushareApiError):
            provider.build_history_from_cache(min_dates=3)

    def test_cache_only_mode_skips_tushare_init(self):
        """cache_only=True must not require tushare/token to be present."""
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        self.assertIsNone(provider.ts_api)
        self.assertIsNone(provider.token)

    def test_cache_only_rejects_live_batch_build(self):
        """Calling a live-only method on a cache-only provider yields a clear error."""
        provider = TushareLiveDataProvider(
            calendar=AshareTradingCalendar(),
            cache_dir=self._cache_dir,
            cache_only=True,
        )
        with self.assertRaises(TushareApiError) as ctx:
            provider.build_batch_for_target_date("2026-03-18", as_of_date="2026-03-17")
        self.assertIn("cache-only", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
