import csv
import json
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from robo_advisor.cli import build_parser, main


def _write_sample_csv(path: Path) -> None:
    rows = [
        {
            "trade_date": "2026-03-16", "ticker": "000001", "name": "平安银行",
            "sector": "金融", "board_strength": "98",
            "catalyst_signal": "1.0", "earnings_signal": "0.8", "return_5d": "10",
            "return_20d": "22", "volume_ratio": "3.0", "turnover_rate": "22",
            "main_fund_flow_pct": "10", "market_breadth": "0.62",
            "index_regime": "0.35", "st_flag": "0",
            "volatility_20d": "20", "intraday_amplitude": "5",
            "notice_count": "0", "notice_bias": "0",
            "notice_summary": "", "next_day_return": "1.5",
        },
        {
            "trade_date": "2026-03-16", "ticker": "002415", "name": "海康威视",
            "sector": "安防", "board_strength": "100",
            "catalyst_signal": "0.95", "earnings_signal": "0.8", "return_5d": "9",
            "return_20d": "20", "volume_ratio": "2.8", "turnover_rate": "18",
            "main_fund_flow_pct": "8", "market_breadth": "0.62",
            "index_regime": "0.35", "st_flag": "0",
            "volatility_20d": "18", "intraday_amplitude": "6",
            "notice_count": "1", "notice_bias": "0.3",
            "notice_summary": "中标", "next_day_return": "2.1",
        },
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


class ParserTests(unittest.TestCase):
    def test_recommend_requires_input(self):
        parser = build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["recommend"])

    def test_recommend_parses_all_args(self):
        parser = build_parser()
        args = parser.parse_args(["recommend", "--input", "data.csv", "--top", "3", "--trade-date", "2026-03-16"])
        self.assertEqual(args.input, "data.csv")
        self.assertEqual(args.top, 3)
        self.assertEqual(args.trade_date, "2026-03-16")

    def test_live_recommend_parses_tushare_token(self):
        parser = build_parser()
        args = parser.parse_args(["live-recommend", "--tushare-token", "abc123"])
        self.assertEqual(args.tushare_token, "abc123")
        self.assertEqual(args.provider, "tushare")
        self.assertEqual(args.top, 1)

    def test_backtest_default_top(self):
        parser = build_parser()
        args = parser.parse_args(["backtest"])
        self.assertEqual(args.top, 1)

    def test_backtest_rejects_input_arg(self):
        parser = build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["backtest", "--input", "data.csv"])


class RecommendCommandTests(unittest.TestCase):
    def test_recommend_outputs_valid_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "sample.csv"
            _write_sample_csv(csv_path)
            with patch("sys.argv", ["prog", "recommend", "--input", str(csv_path), "--top", "2"]):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    main()
            output = json.loads(mock_out.getvalue())
        self.assertIsInstance(output, list)
        self.assertEqual(len(output), 2)
        self.assertIn("rank", output[0])
        self.assertIn("ticker", output[0])
        self.assertIn("score", output[0])
        self.assertEqual(output[0]["rank"], 1)

    def test_recommend_invalid_trade_date_exits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "sample.csv"
            _write_sample_csv(csv_path)
            with patch("sys.argv", ["prog", "recommend", "--input", str(csv_path), "--trade-date", "2026-03-14"]):
                with self.assertRaises(SystemExit):
                    main()

    def test_recommend_missing_trade_date_exits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "sample.csv"
            _write_sample_csv(csv_path)
            with patch("sys.argv", ["prog", "recommend", "--input", str(csv_path), "--trade-date", "2099-01-01"]):
                with self.assertRaises(SystemExit):
                    main()


class BacktestCommandTests(unittest.TestCase):
    def test_backtest_from_cache_outputs_valid_json(self):
        from tests.test_providers import FakeTushareApi, _populate_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "cache"
            _populate_cache(
                cache_dir,
                ["20260310", "20260311", "20260312", "20260313", "20260316", "20260317"],
                FakeTushareApi(),
            )
            with patch("robo_advisor.cache.DEFAULT_CACHE_DIR", cache_dir):
                with patch("sys.argv", ["prog", "backtest", "--top", "1"]):
                    with patch("sys.stdout", new_callable=StringIO) as mock_out:
                        main()
            output = json.loads(mock_out.getvalue())
        self.assertIn("summary", output)
        self.assertIn("daily_results", output)
        self.assertIn("days", output["summary"])
        self.assertIn("average_max_return_1_5d", output["summary"])
        self.assertIn("significant_hit_rate", output["summary"])


class CalibrateCommandTests(unittest.TestCase):
    def test_calibrate_from_cache_outputs_valid_json(self):
        from robo_advisor.cache import save_json_cache
        from robo_advisor.providers import TushareLiveDataProvider
        from tests.test_providers import FakeTushareApi, _populate_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "cache"
            _populate_cache(
                cache_dir,
                ["20260310", "20260311", "20260312", "20260313", "20260316", "20260317"],
                FakeTushareApi(),
            )
            with patch("robo_advisor.cache.DEFAULT_CACHE_DIR", cache_dir):
                with patch("sys.argv", [
                    "prog", "calibrate",
                    "--top", "1", "--iterations", "5", "--seed", "1",
                ]):
                    with patch("sys.stdout", new_callable=StringIO) as mock_out:
                        main()
            output = json.loads(mock_out.getvalue())
        self.assertIn("weights", output)
        self.assertIn("metric", output)
        self.assertIn("average_max_return_1_5d", output)
        self.assertIn("significant_hit_rate", output)
        self.assertIn("market", output["weights"])
        self.assertIn("risk_penalty", output["weights"])

    def test_calibrate_parser(self):
        parser = build_parser()
        args = parser.parse_args(["calibrate", "--iterations", "100", "--seed", "7"])
        self.assertEqual(args.iterations, 100)
        self.assertEqual(args.seed, 7)


if __name__ == "__main__":
    unittest.main()
