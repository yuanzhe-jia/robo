from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from robo_advisor.providers import TushareLiveDataProvider
from robo_advisor.scoring import ShortTermScorer
from robo_advisor.database import RecommendationDB, format_record_for_api

app = FastAPI(title="Robo Advisor API", version="1.0")

# 获取项目根目录和数据目录路径
APP_DIR = Path(__file__).parent
PROJECT_ROOT = APP_DIR.parent.parent  # 从 scripts/frontend -> scripts/ -> 项目根目录
DATA_DIR = PROJECT_ROOT / "data"

# 初始化推荐结果数据库
recommendation_db = RecommendationDB(db_path=DATA_DIR / "recommendations.db")

# 挂载静态文件服务（css 和 js）
app.mount("/static/css", StaticFiles(directory=APP_DIR / "css"), name="css")
app.mount("/static/js", StaticFiles(directory=APP_DIR / "js"), name="js")


@app.get("/")
async def root():
    """返回前端页面"""
    from fastapi.responses import FileResponse
    return FileResponse(APP_DIR / "index.html")


@app.get("/api/recommend")
async def get_recommendation() -> Dict[str, Any]:
    """获取下一个交易日的推荐股票"""
    try:
        # 确保环境变量已设置
        if "TUSHARE_TOKEN" not in os.environ:
            token_path = PROJECT_ROOT / ".env"
            if token_path.exists():
                with open(token_path, 'r') as f:
                    for line in f:
                        if line.strip() and '=' in line:
                            key, value = line.strip().split('=', 1)
                            os.environ[key] = value
        
        provider = TushareLiveDataProvider.create()
        batch = provider.build_batch_for_target_date()
        
        scorer = ShortTermScorer()
        recommendations = scorer.rank(
            batch.snapshots,
            top_n=1,
            historical_snapshots=batch.historical_snapshots
        )
        
        result = {
            "meta": {
                "provider": batch.provider,
                "target_date": batch.target_date,
                "feature_trade_date": batch.feature_trade_date,
                "warnings": batch.warnings,
                "stock_count": len(batch.snapshots)
            },
            "recommendations": [
                {
                    "rank": i + 1,
                    "ticker": rec.snapshot.ticker,
                    "name": rec.snapshot.name,
                    "sector": rec.snapshot.sector,
                    "score": rec.total_score,
                    "confidence": rec.confidence,
                    "factor_scores": rec.factor_scores,
                    "reasons": rec.reasons
                }
                for i, rec in enumerate(recommendations)
            ]
        }
        
        return result
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/history")
async def get_history() -> List[Dict[str, Any]]:
    """获取历史推荐记录（从数据库读取预计算结果）"""
    try:
        rows = recommendation_db.get_history(limit=100)
        return [format_record_for_api(row) for row in rows]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/last-update")
async def get_last_update() -> Dict[str, str | None]:
    """获取数据库中推荐结果的最新更新时间"""
    try:
        update_time = recommendation_db.get_latest_update_time()
        return {"last_update": update_time}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/recompute")
async def recompute_recommendations(mode: str = "daily") -> Dict[str, Any]:
    """手动触发推荐结果重新计算"""
    try:
        if mode == "daily":
            # 计算当日推荐
            if "TUSHARE_TOKEN" not in os.environ:
                token_path = PROJECT_ROOT / ".env"
                if token_path.exists():
                    with open(token_path, 'r') as f:
                        for line in f:
                            if line.strip() and '=' in line:
                                key, value = line.strip().split('=', 1)
                                os.environ[key] = value

            provider = TushareLiveDataProvider.create(cache_dir=DATA_DIR / "cache")
            batch = provider.build_batch_for_target_date()

            scorer = ShortTermScorer()
            recommendations = scorer.rank(
                batch.snapshots,
                top_n=1,
                historical_snapshots=batch.historical_snapshots
            )

            from robo_advisor.database import RecommendationRecord
            count = 0
            for rec in recommendations:
                record = RecommendationRecord.from_dict({
                    "date": batch.target_date,
                    "feature_trade_date": batch.feature_trade_date,
                    "ticker": rec.snapshot.ticker,
                    "name": rec.snapshot.name,
                    "sector": rec.snapshot.sector,
                    "score": rec.total_score,
                    "confidence": rec.confidence,
                    "factor_scores": rec.factor_scores,
                    "reasons": rec.reasons
                })
                recommendation_db.save_recommendation(record)
                count += 1

            return {"success": True, "mode": mode, "saved": count, "date": batch.target_date}
        else:
            return {"success": False, "error": "Invalid mode. Use 'daily'."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)