import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from robo_advisor.trading_calendar import AshareTradingCalendar


class CalendarTests(unittest.TestCase):
    def test_weekend_is_not_trading_day(self):
        calendar = AshareTradingCalendar()
        self.assertFalse(calendar.is_trading_day("2026-03-14"))

    def test_previous_trading_day_for_2026_03_17(self):
        calendar = AshareTradingCalendar()
        self.assertEqual(calendar.previous_trading_day("2026-03-17").isoformat(), "2026-03-16")

    def test_holiday_is_not_trading_day(self):
        calendar = AshareTradingCalendar()
        self.assertFalse(calendar.is_trading_day("2026-02-18"))

    def test_trading_days_between(self):
        calendar = AshareTradingCalendar()
        days = calendar.trading_days_between("2026-03-09", "2026-03-13")
        self.assertEqual(len(days), 5)
        self.assertEqual(days[0], date(2026, 3, 9))
        self.assertEqual(days[-1], date(2026, 3, 13))

    def test_trading_days_between_skips_weekend(self):
        calendar = AshareTradingCalendar()
        days = calendar.trading_days_between("2026-03-13", "2026-03-17")
        self.assertEqual(len(days), 3)
        isos = [d.isoformat() for d in days]
        self.assertNotIn("2026-03-14", isos)
        self.assertNotIn("2026-03-15", isos)


class TushareCalendarTests(unittest.TestCase):
    def test_from_tushare_uses_trade_cal(self):
        class FakeApi:
            def trade_cal(self, exchange="SSE", start_date="", end_date="", **kw):
                s = date(int(start_date[:4]), int(start_date[4:6]), int(start_date[6:8]))
                e = date(int(end_date[:4]), int(end_date[4:6]), int(end_date[6:8]))
                records = []
                cur = s
                while cur <= e:
                    records.append({
                        "exchange": "SSE",
                        "cal_date": cur.strftime("%Y%m%d"),
                        "is_open": 1 if cur.weekday() < 5 else 0,
                    })
                    cur += timedelta(days=1)
                return records

        with tempfile.TemporaryDirectory() as tmpdir:
            cal = AshareTradingCalendar.from_tushare(FakeApi(), cache_dir=Path(tmpdir))
            self.assertTrue(cal.is_tushare_backed)
            self.assertTrue(cal.is_trading_day("2026-03-16"))
            self.assertFalse(cal.is_trading_day("2026-03-14"))

    def test_explicit_trading_days_mode(self):
        days = [date(2026, 3, 16), date(2026, 3, 17)]
        cal = AshareTradingCalendar(trading_days=days)
        self.assertTrue(cal.is_tushare_backed)
        self.assertTrue(cal.is_trading_day("2026-03-16"))
        self.assertFalse(cal.is_trading_day("2026-03-13"))


if __name__ == "__main__":
    unittest.main()
