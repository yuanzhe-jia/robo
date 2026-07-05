import csv
import tempfile
import unittest
from pathlib import Path

from robo_advisor.io import group_by_trade_date, load_snapshots, save_snapshots
from robo_advisor.models import StockSnapshot


def _make_snapshot(**overrides):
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
        "notice_count": 0,
        "notice_bias": 0.0,
        "notice_summary": "",
        "next_day_return": 1.0,
    }
    base.update(overrides)
    return StockSnapshot(**base)


REQUIRED_COLUMNS = [
    "trade_date", "ticker", "name", "sector", "board_strength",
    "catalyst_signal", "earnings_signal",
    "return_5d", "return_20d", "volume_ratio", "turnover_rate",
    "main_fund_flow_pct", "market_breadth", "index_regime",
    "st_flag", "volatility_20d",
]


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


class LoadSnapshotsTests(unittest.TestCase):
    def test_load_valid_csv(self):
        row = {
            "trade_date": "2026-03-16", "ticker": "000001", "name": "平安银行",
            "sector": "金融", "board_strength": "70.0",
            "catalyst_signal": "0.4", "earnings_signal": "0.2", "return_5d": "3.0",
            "return_20d": "8.0", "volume_ratio": "1.5", "turnover_rate": "4.5",
            "main_fund_flow_pct": "1.8", "market_breadth": "0.62",
            "index_regime": "0.35", "st_flag": "0",
            "volatility_20d": "20.0", "intraday_amplitude": "5.0",
            "notice_count": "1", "notice_bias": "0.1",
            "notice_summary": "增持", "next_day_return": "1.5",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "test.csv"
            _write_csv(path, list(row.keys()), [row])
            snapshots = load_snapshots(path)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].ticker, "000001")
        self.assertAlmostEqual(snapshots[0].board_strength, 70.0)
        self.assertAlmostEqual(snapshots[0].next_day_return, 1.5)

    def test_load_empty_csv(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "empty.csv"
            _write_csv(path, REQUIRED_COLUMNS, [])
            snapshots = load_snapshots(path)
        self.assertEqual(snapshots, [])

    def test_load_missing_optional_fields_get_defaults(self):
        row = {
            "trade_date": "2026-03-16", "ticker": "000001", "name": "Test",
            "sector": "金融", "board_strength": "70",
            "catalyst_signal": "0", "earnings_signal": "0", "return_5d": "0",
            "return_20d": "0", "volume_ratio": "1", "turnover_rate": "1",
            "main_fund_flow_pct": "0", "market_breadth": "0.5",
            "index_regime": "0", "st_flag": "0",
            "volatility_20d": "10",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "partial.csv"
            _write_csv(path, list(row.keys()), [row])
            snapshots = load_snapshots(path)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].intraday_amplitude, 0.0)
        self.assertIsNone(snapshots[0].next_day_return)

    def test_load_missing_required_column_raises_with_message(self):
        row = {"ticker": "000001", "name": "Test"}
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "bad.csv"
            _write_csv(path, list(row.keys()), [row])
            with self.assertRaises(KeyError) as ctx:
                load_snapshots(path)
            self.assertIn("missing required columns", str(ctx.exception))

    def test_load_bad_numeric_value_raises_with_message(self):
        row = {
            "trade_date": "2026-03-16", "ticker": "000001", "name": "Test",
            "sector": "金融", "board_strength": "NOT_A_NUMBER",
            "catalyst_signal": "0", "earnings_signal": "0",
            "return_5d": "0", "return_20d": "0", "volume_ratio": "1",
            "turnover_rate": "1", "main_fund_flow_pct": "0",
            "market_breadth": "0.5", "index_regime": "0", "st_flag": "0",
            "volatility_20d": "10",
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "bad_num.csv"
            _write_csv(path, list(row.keys()), [row])
            with self.assertRaises(ValueError) as ctx:
                load_snapshots(path)
            self.assertIn("board_strength", str(ctx.exception))
            self.assertIn("NOT_A_NUMBER", str(ctx.exception))

    def test_load_nonexistent_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_snapshots("/nonexistent/path/file.csv")


class GroupByTradeDateTests(unittest.TestCase):
    def test_groups_sorted_by_date(self):
        s1 = _make_snapshot(trade_date="2026-03-17")
        s2 = _make_snapshot(trade_date="2026-03-16")
        s3 = _make_snapshot(trade_date="2026-03-17", ticker="000002")
        grouped = group_by_trade_date([s1, s2, s3])
        self.assertEqual(list(grouped.keys()), ["2026-03-16", "2026-03-17"])
        self.assertEqual(len(grouped["2026-03-17"]), 2)

    def test_empty_input(self):
        self.assertEqual(group_by_trade_date([]), {})


class SaveSnapshotsTests(unittest.TestCase):
    def test_save_and_reload_roundtrip(self):
        original = [
            _make_snapshot(ticker="000001", next_day_return=1.5),
            _make_snapshot(ticker="000002", next_day_return=None),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "out.csv"
            save_snapshots(path, original)
            reloaded = load_snapshots(path)
        self.assertEqual(len(reloaded), 2)
        self.assertEqual(reloaded[0].ticker, "000001")
        self.assertAlmostEqual(reloaded[0].next_day_return, 1.5)
        self.assertIsNone(reloaded[1].next_day_return)

    def test_save_empty_raises(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "empty.csv"
            with self.assertRaises(ValueError):
                save_snapshots(path, [])


if __name__ == "__main__":
    unittest.main()
