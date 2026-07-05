"""
推荐结果预计算脚本
每天收盘后自动运行，计算当日推荐结果并存储到数据库
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from datetime import datetime

# 添加项目根目录到路径
project_root = Path(__file__).resolve().parent.parent.parent  # 从 scripts/backend -> scripts/ -> 项目根目录
sys.path.insert(0, str(project_root))

from robo_advisor.providers import TushareLiveDataProvider
from robo_advisor.scoring import ShortTermScorer
from robo_advisor.database import RecommendationDB, RecommendationRecord
from robo_advisor.trading_calendar import AshareTradingCalendar


def load_env():
    """加载环境变量"""
    if "TUSHARE_TOKEN" not in os.environ:
        token_path = project_root / ".env"
        if token_path.exists():
            with open(token_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and '=' in line:
                        key, value = line.strip().split('=', 1)
                        os.environ[key] = value


def compute_and_save_all_history():
    """计算所有历史数据并保存到数据库"""
    load_env()

    cache_dir = project_root / "data" / "cache"
    db = RecommendationDB(db_path=project_root / "data" / "recommendations.db")

    provider = TushareLiveDataProvider.create(cache_dir=cache_dir)
    scorer = ShortTermScorer()

    try:
        history = provider.build_history_from_cache(min_dates=1)
    except Exception as e:
        print(f"Error loading history: {e}")
        return 0

    count = 0
    for date_str, snapshots in sorted(history.items()):
        recommendations = scorer.rank(
            snapshots,
            top_n=1,
            historical_snapshots={d: history[d] for d in history if d < date_str}
        )

        for rec in recommendations:
            record = RecommendationRecord.from_dict({
                "date": date_str,
                "feature_trade_date": date_str,
                "ticker": rec.snapshot.ticker,
                "name": rec.snapshot.name,
                "sector": rec.snapshot.sector,
                "score": rec.total_score,
                "confidence": rec.confidence,
                "factor_scores": rec.factor_scores,
                "reasons": rec.reasons
            })
            db.save_recommendation(record)
            count += 1
            print(f"Saved: {date_str} - {rec.snapshot.ticker} ({rec.snapshot.name})")

    print(f"\nTotal saved: {count} records")
    return count


def compute_and_save_daily():
    """计算当日推荐结果并保存到数据库"""
    load_env()

    # 检查今天是否是交易日
    trading_calendar = AshareTradingCalendar()
    today = datetime.now().date()
    if not trading_calendar.is_trading_day(today):
        print(f"Today ({today}) is not a trading day. Skipping computation.")
        return 0

    cache_dir = project_root / "data" / "cache"
    db = RecommendationDB(db_path=project_root / "data" / "recommendations.db")

    provider = TushareLiveDataProvider.create(cache_dir=cache_dir)
    batch = provider.build_batch_for_target_date()

    scorer = ShortTermScorer()
    recommendations = scorer.rank(
        batch.snapshots,
        top_n=1,
        historical_snapshots=batch.historical_snapshots
    )

    target_date = batch.target_date
    feature_trade_date = batch.feature_trade_date
    count = 0
    for rec in recommendations:
        record = RecommendationRecord.from_dict({
            "date": target_date,
            "feature_trade_date": feature_trade_date,
            "ticker": rec.snapshot.ticker,
            "name": rec.snapshot.name,
            "sector": rec.snapshot.sector,
            "score": rec.total_score,
            "confidence": rec.confidence,
            "factor_scores": rec.factor_scores,
            "reasons": rec.reasons
        })
        db.save_recommendation(record)
        count += 1
        print(f"Saved: {target_date} (feature: {feature_trade_date}) - {rec.snapshot.ticker} ({rec.snapshot.name}) - Score: {rec.total_score:.2f}")

    print(f"\nDaily computation complete. Saved {count} records for {target_date}")
    return count


def main():
    """主入口"""
    import argparse
    parser = argparse.ArgumentParser(description="预计算推荐结果")
    parser.add_argument("--mode", choices=["all", "daily"], default="all",
                        help="all: 计算所有历史, daily: 仅计算当日")
    args = parser.parse_args()

    if args.mode == "daily":
        compute_and_save_daily()
    else:
        compute_and_save_all_history()


if __name__ == "__main__":
    main()
