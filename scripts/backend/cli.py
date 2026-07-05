from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from statistics import mean

from .trading_calendar import AshareTradingCalendar
from .io import group_by_trade_date, load_snapshots
from .io import save_snapshots
from .providers import TushareApiError, TushareLiveDataProvider, batch_to_serializable
from .scoring import FactorWeights, ShortTermScorer, calibrate


def _latest_trade_date(grouped: dict[str, list], calendar: AshareTradingCalendar) -> str:
    return calendar.latest_available_trading_day(grouped)


def _load_weights(path: str | None) -> FactorWeights | None:
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    w = data.get("weights", data)
    return FactorWeights(**{k: float(v) for k, v in w.items()})


def _build_scorer(args) -> ShortTermScorer:
    weights = _load_weights(getattr(args, "weights_json", None))
    return ShortTermScorer(weights=weights)


def _load_history_from_cache() -> dict:
    from .cache import DEFAULT_CACHE_DIR
    provider = TushareLiveDataProvider(
        calendar=AshareTradingCalendar(),
        cache_dir=DEFAULT_CACHE_DIR,
        cache_only=True,
    )
    try:
        return provider.build_history_from_cache()
    except TushareApiError as exc:
        raise SystemExit(str(exc)) from exc


def _print_circuit_breaker_warning(snapshots, scorer: ShortTermScorer | None = None) -> None:
    breadth = snapshots[0].market_breadth if snapshots else 0.0
    payload: dict = {
        "warning": "market circuit breaker triggered — no recommendations issued",
        "market_breadth": round(breadth, 4),
        "stock_count": len(snapshots),
    }
    if scorer is not None and snapshots:
        preview = scorer.rank(
            snapshots,
            top_n=1,
            min_market_breadth=0.0,
            min_top_score=0.0,
            min_turnover_rate=0.0,
            min_liquidity_score=0.0,
            max_risk_score=None,
        )
        if preview:
            payload["top_score_if_issued"] = preview[0].total_score
            payload["top_turnover_rate_if_issued"] = preview[0].snapshot.turnover_rate
            payload["top_liquidity_score_if_issued"] = preview[0].factor_scores["liquidity"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _print_recommendations(recommendations) -> None:
    payload = []
    for rank, item in enumerate(recommendations, start=1):
        payload.append(
            {
                "rank": rank,
                "trade_date": item.snapshot.trade_date,
                "ticker": item.snapshot.ticker,
                "name": item.snapshot.name,
                "sector": item.snapshot.sector,
                "score": item.total_score,
                "confidence": item.confidence,
                "factor_scores": item.factor_scores,
                "reasons": item.reasons,
            }
        )
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _print_live_recommendations(batch, recommendations) -> None:
    payload = {
        "meta": batch_to_serializable(batch),
        "recommendations": [
            {
                "rank": rank,
                "ticker": item.snapshot.ticker,
                "name": item.snapshot.name,
                "sector": item.snapshot.sector,
                "score": item.total_score,
                "confidence": item.confidence,
                "factor_scores": item.factor_scores,
                "reasons": item.reasons,
            }
            for rank, item in enumerate(recommendations, start=1)
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _print_backtest(results) -> None:
    payload = {
        "summary": {
            "days": len(results),
            "average_max_return_1_5d": round(mean(result.average_max_return_1_5d for result in results), 3) if results else 0.0,
            "significant_hit_rate": round(mean(result.significant_hit_rate for result in results), 3) if results else 0.0,
            "strict_hit_rate": round(mean(result.strict_hit_rate for result in results), 3) if results else 0.0,
            "average_next_day_return": round(mean(result.average_next_day_return for result in results), 3) if results else 0.0,
            "average_5d_return": round(mean(result.average_5d_return for result in results), 3) if results else 0.0,
        },
        "daily_results": [
            {
                "trade_date": result.trade_date,
                "average_next_day_return": result.average_next_day_return,
                "average_max_return_1_5d": result.average_max_return_1_5d,
                "average_5d_return": result.average_5d_return,
                "significant_hit_rate": result.significant_hit_rate,
                "strict_hit_rate": result.strict_hit_rate,
                "picks": [
                    {
                        "ticker": pick.snapshot.ticker,
                        "name": pick.snapshot.name,
                        "score": pick.total_score,
                        "next_day_return": pick.snapshot.next_day_return,
                        "future_return_3d": pick.snapshot.future_return_3d,
                        "future_return_5d": pick.snapshot.future_return_5d,
                        "future_max_return_1_5d": pick.snapshot.future_max_return_1_5d,
                    }
                    for pick in result.picks
                ],
            }
            for result in results
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Short-term A-share robo advisor prototype.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    recommend = subparsers.add_parser("recommend", help="Recommend post-close candidates for the next trading day.")
    recommend.add_argument("--input", required=True, help="CSV path")
    recommend.add_argument("--top", type=int, default=1, help="Top N picks")
    recommend.add_argument("--trade-date", help="Specific trade date; default is latest date in file")
    recommend.add_argument("--weights-json", help="JSON file with custom FactorWeights (output of calibrate)")

    backtest = subparsers.add_parser("backtest", help="Backtest historical picks using cached live-recommend data.")
    backtest.add_argument("--top", type=int, default=1, help="Top N picks per day")
    backtest.add_argument("--weights-json", help="JSON file with custom FactorWeights (output of calibrate)")

    cal = subparsers.add_parser("calibrate", help="Search for optimal scoring weights using cached live-recommend data.")
    cal.add_argument("--top", type=int, default=1, help="Top N picks per day")
    cal.add_argument("--iterations", type=int, default=300, help="Search iterations")
    cal.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")

    live = subparsers.add_parser("live-recommend", help="Recommend post-close candidates from Tushare A-share data.")
    live.add_argument("--provider", choices=["tushare"], default="tushare", help="Live data provider")
    live.add_argument("--tushare-token", help="Tushare Pro API token; defaults to TUSHARE_TOKEN env var")
    live.add_argument("--target-date", help="Target trading day in YYYY-MM-DD format; default is next trading day")
    live.add_argument("--as-of-date", help="Date used for trading-calendar logic; defaults to today")
    live.add_argument("--top", type=int, default=1, help="Top N picks")
    live.add_argument("--weights-json", help="JSON file with custom FactorWeights (output of calibrate)")
    live.add_argument("--output", help="Optional CSV path to save the generated snapshot dataset")
    live.add_argument("--universe-limit", type=int, help="Optional limit for live universe size during debugging")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "live-recommend":
        try:
            provider = TushareLiveDataProvider.create(
                token=args.tushare_token,
            )
            batch = provider.build_batch_for_target_date(
                args.target_date,
                as_of_date=args.as_of_date,
                universe_limit=args.universe_limit,
            )
        except (ValueError, TushareApiError) as exc:
            raise SystemExit(str(exc)) from exc
        if args.output:
            save_snapshots(args.output, batch.snapshots)
        scorer = _build_scorer(args)
        recommendations = scorer.rank(
            batch.snapshots, top_n=args.top,
            historical_snapshots=batch.historical_snapshots,
        )
        if not recommendations and batch.snapshots:
            _print_circuit_breaker_warning(batch.snapshots, scorer)
            return
        _print_live_recommendations(batch, recommendations)
        return

    if args.command == "calibrate":
        grouped = _load_history_from_cache()
        weights, summary = calibrate(
            grouped, top_n=args.top, iterations=args.iterations, seed=args.seed,
        )
        payload = {"weights": asdict(weights), **summary}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.command == "backtest":
        grouped = _load_history_from_cache()
        scorer = _build_scorer(args)
        results = scorer.backtest(grouped, top_n=args.top)
        _print_backtest(results)
        return

    if args.command == "recommend":
        snapshots = load_snapshots(args.input)
        grouped = group_by_trade_date(snapshots)
        calendar = AshareTradingCalendar()
        scorer = _build_scorer(args)
        if args.trade_date:
            try:
                calendar.ensure_trading_day(args.trade_date, label="trade_date")
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
        trade_date = args.trade_date or _latest_trade_date(grouped, calendar)
        if trade_date not in grouped:
            raise SystemExit(f"trade_date {trade_date} not found in input data")
        historical = {day: grouped[day] for day in sorted(grouped) if day < trade_date}
        recommendations = scorer.rank(grouped[trade_date], top_n=args.top, historical_snapshots=historical)
        if not recommendations and grouped[trade_date]:
            _print_circuit_breaker_warning(grouped[trade_date], scorer)
            return
        _print_recommendations(recommendations)
        return

    raise SystemExit(f"unsupported command: {args.command}")


if __name__ == "__main__":
    main()
