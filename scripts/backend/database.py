from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "recommendations.db"


@dataclass
class RecommendationRecord:
    """推荐记录数据类"""
    id: int | None = None
    date: str = ""
    feature_trade_date: str = ""
    ticker: str = ""
    name: str = ""
    sector: str = ""
    score: float = 0.0
    confidence: float = 0.0
    factor_scores: str = "{}"  # JSON 字符串
    reasons: str = "[]"  # JSON 字符串

    @classmethod
    def from_dict(cls, data: dict) -> "RecommendationRecord":
        """从字典创建推荐记录"""
        factor_scores = data["factor_scores"]
        reasons = data["reasons"]
        
        # 如果是字典或列表，序列化为 JSON 字符串
        if isinstance(factor_scores, (dict, list)):
            factor_scores = json.dumps(factor_scores, ensure_ascii=False)
        if isinstance(reasons, list):
            reasons = json.dumps(reasons, ensure_ascii=False)
        
        return cls(
            id=data.get("id"),
            date=data["date"],
            feature_trade_date=data.get("feature_trade_date", data["date"]),
            ticker=data["ticker"],
            name=data["name"],
            sector=data["sector"],
            score=data["score"],
            confidence=data["confidence"],
            factor_scores=factor_scores,
            reasons=reasons,
        )

    def to_dict(self) -> dict:
        """转换为字典"""
        return {
            "id": self.id,
            "date": self.date,
            "feature_trade_date": self.feature_trade_date,
            "ticker": self.ticker,
            "name": self.name,
            "sector": self.sector,
            "score": self.score,
            "confidence": self.confidence,
            "factor_scores": json.loads(self.factor_scores),
            "reasons": json.loads(self.reasons),
        }


class RecommendationDB:
    """推荐结果数据库管理类"""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self._init_db()

    def _init_db(self) -> None:
        """初始化数据库表"""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS recommendations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    feature_trade_date TEXT,
                    ticker TEXT NOT NULL,
                    name TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    score REAL NOT NULL,
                    confidence REAL NOT NULL,
                    factor_scores TEXT NOT NULL,
                    reasons TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(date, ticker)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_date ON recommendations(date)
            """)
            self._migrate_if_needed(conn)

    def _migrate_if_needed(self, conn: sqlite3.Connection) -> None:
        """迁移旧数据库，添加 feature_trade_date 列"""
        cursor = conn.execute("PRAGMA table_info(recommendations)")
        columns = {row[1] for row in cursor.fetchall()}
        if "feature_trade_date" not in columns:
            conn.execute("ALTER TABLE recommendations ADD COLUMN feature_trade_date TEXT")
            conn.execute("UPDATE recommendations SET feature_trade_date = date WHERE feature_trade_date IS NULL")

    def save_recommendation(self, record: RecommendationRecord) -> int:
        """保存单条推荐记录（存在则更新）"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                INSERT INTO recommendations (date, feature_trade_date, ticker, name, sector, score, confidence, factor_scores, reasons)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date, ticker) DO UPDATE SET
                    feature_trade_date = excluded.feature_trade_date,
                    name = excluded.name,
                    sector = excluded.sector,
                    score = excluded.score,
                    confidence = excluded.confidence,
                    factor_scores = excluded.factor_scores,
                    reasons = excluded.reasons
            """, (
                record.date, record.feature_trade_date, record.ticker, record.name, record.sector,
                record.score, record.confidence, record.factor_scores, record.reasons
            ))
            conn.commit()
            return cursor.lastrowid or 0

    def save_recommendations(self, records: list[RecommendationRecord]) -> int:
        """批量保存推荐记录"""
        count = 0
        with sqlite3.connect(self.db_path) as conn:
            for record in records:
                conn.execute("""
                    INSERT INTO recommendations (date, feature_trade_date, ticker, name, sector, score, confidence, factor_scores, reasons)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(date, ticker) DO UPDATE SET
                        feature_trade_date = excluded.feature_trade_date,
                        name = excluded.name,
                        sector = excluded.sector,
                        score = excluded.score,
                        confidence = excluded.confidence,
                        factor_scores = excluded.factor_scores,
                        reasons = excluded.reasons
                """, (
                    record.date, record.feature_trade_date, record.ticker, record.name, record.sector,
                    record.score, record.confidence, record.factor_scores, record.reasons
                ))
                count += 1
            conn.commit()
        return count

    def get_history(self, limit: int = 100) -> list[dict[str, Any]]:
        """获取历史推荐记录"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
                SELECT * FROM recommendations
                ORDER BY date DESC
                LIMIT ?
            """, (limit,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_by_date(self, date: str) -> list[dict[str, Any]]:
        """获取指定日期的推荐记录"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
                SELECT * FROM recommendations
                WHERE date = ?
            """, (date,))
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_latest_date(self) -> str | None:
        """获取最新推荐日期"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                SELECT MAX(date) as max_date FROM recommendations
            """)
            row = cursor.fetchone()
            return row[0] if row else None

    def get_latest_update_time(self) -> str | None:
        """获取数据库文件的最新修改时间"""
        if not self.db_path.exists():
            return None
        
        # 获取文件修改时间
        import os
        mtime = os.path.getmtime(self.db_path)
        from datetime import datetime
        return datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M:%S')

    def get_all_dates(self) -> list[str]:
        """获取所有推荐日期"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                SELECT DISTINCT date FROM recommendations ORDER BY date DESC
            """)
            return [row[0] for row in cursor.fetchall()]

    def delete_by_date(self, date: str) -> int:
        """删除指定日期的推荐记录"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("DELETE FROM recommendations WHERE date = ?", (date,))
            conn.commit()
            return cursor.rowcount

    def clear_all(self) -> int:
        """清空所有推荐记录"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("DELETE FROM recommendations")
            conn.commit()
            return cursor.rowcount


def format_record_for_api(row: dict) -> dict:
    """将数据库行格式化为 API 响应格式"""
    factor_scores = json.loads(row["factor_scores"])
    reasons = json.loads(row["reasons"])
    return {
        "date": row["date"],
        "feature_trade_date": row.get("feature_trade_date") or row["date"],
        "ticker": row["ticker"],
        "name": row["name"],
        "sector": row["sector"],
        "score": row["score"],
        "confidence": row["confidence"],
        "factor_scores": factor_scores,
        "reasons": reasons,
    }
