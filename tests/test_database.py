"""
测试推荐结果数据库模块
"""
import json
import tempfile
import pytest
from pathlib import Path

from robo_advisor.database import (
    RecommendationDB,
    RecommendationRecord,
    format_record_for_api,
)


class TestRecommendationRecord:
    """测试推荐记录数据类"""

    def test_from_dict(self):
        """测试从字典创建记录"""
        data = {
            "date": "2024-01-01",
            "ticker": "000001",
            "name": "平安银行",
            "sector": "银行",
            "score": 85.5,
            "confidence": 0.75,
            "factor_scores": {"market": 80, "sector": 90},
            "reasons": ["板块强势", "资金流入"]
        }
        record = RecommendationRecord.from_dict(data)

        assert record.date == "2024-01-01"
        assert record.ticker == "000001"
        assert record.name == "平安银行"
        assert record.sector == "银行"
        assert record.score == 85.5
        assert record.confidence == 0.75
        assert json.loads(record.factor_scores) == {"market": 80, "sector": 90}
        assert json.loads(record.reasons) == ["板块强势", "资金流入"]

    def test_to_dict(self):
        """测试转换为字典"""
        record = RecommendationRecord(
            id=1,
            date="2024-01-01",
            ticker="000001",
            name="平安银行",
            sector="银行",
            score=85.5,
            confidence=0.75,
            factor_scores='{"market": 80, "sector": 90}',
            reasons='["板块强势", "资金流入"]'
        )
        result = record.to_dict()

        assert result["date"] == "2024-01-01"
        assert result["ticker"] == "000001"
        assert result["factor_scores"] == {"market": 80, "sector": 90}
        assert result["reasons"] == ["板块强势", "资金流入"]


class TestRecommendationDB:
    """测试数据库管理类"""

    @pytest.fixture
    def db_path(self):
        """创建临时数据库"""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = Path(f.name)
        yield db_path
        # 清理
        if db_path.exists():
            db_path.unlink()

    @pytest.fixture
    def db(self, db_path):
        """创建数据库实例"""
        return RecommendationDB(db_path=db_path)

    def test_init_db(self, db):
        """测试数据库初始化"""
        assert db.db_path.exists()

    def test_save_recommendation(self, db):
        """测试保存单条推荐记录"""
        record = RecommendationRecord(
            id=None,
            date="2024-01-01",
            ticker="000001",
            name="平安银行",
            sector="银行",
            score=85.5,
            confidence=0.75,
            factor_scores={"market": 80},
            reasons=["强势"]
        )

        record_id = db.save_recommendation(record)
        assert record_id > 0

        # 验证保存成功
        results = db.get_by_date("2024-01-01")
        assert len(results) == 1
        assert results[0]["ticker"] == "000001"
        assert results[0]["name"] == "平安银行"

    def test_save_duplicate(self, db):
        """测试重复保存（应该更新）"""
        record1 = RecommendationRecord(
            id=None,
            date="2024-01-01",
            ticker="000001",
            name="平安银行",
            sector="银行",
            score=85.5,
            confidence=0.75,
            factor_scores={"market": 80},
            reasons=["强势"]
        )

        record2 = RecommendationRecord(
            id=None,
            date="2024-01-01",
            ticker="000001",
            name="平安银行（更新）",
            sector="银行",
            score=90.0,
            confidence=0.80,
            factor_scores={"market": 90},
            reasons=["强势", "更新"]
        )

        db.save_recommendation(record1)
        db.save_recommendation(record2)

        # 验证只保存了一条且数据已更新
        results = db.get_by_date("2024-01-01")
        assert len(results) == 1
        assert results[0]["score"] == 90.0
        assert results[0]["name"] == "平安银行（更新）"

    def test_save_multiple_records(self, db):
        """测试批量保存"""
        records = [
            RecommendationRecord(
                id=None,
                date="2024-01-01",
                ticker=f"00000{i}",
                name=f"股票{i}",
                sector="板块",
                score=80.0 + i,
                confidence=0.70,
                factor_scores={"market": 80},
                reasons=["理由"]
            )
            for i in range(5)
        ]

        count = db.save_recommendations(records)
        assert count == 5

        results = db.get_history(limit=10)
        assert len(results) == 5

    def test_get_history(self, db):
        """测试获取历史记录"""
        # 添加多条记录
        for i in range(10):
            record = RecommendationRecord(
                id=None,
                date=f"2024-01-{i+1:02d}",
                ticker=f"00000{i}",
                name=f"股票{i}",
                sector="板块",
                score=80.0,
                confidence=0.70,
                factor_scores={"market": 80},
                reasons=["理由"]
            )
            db.save_recommendation(record)

        # 验证按日期倒序
        results = db.get_history(limit=5)
        assert len(results) == 5
        assert results[0]["date"] >= results[1]["date"]

    def test_get_latest_date(self, db):
        """测试获取最新日期"""
        assert db.get_latest_date() is None

        record = RecommendationRecord(
            id=None,
            date="2024-06-15",
            ticker="000001",
            name="股票",
            sector="板块",
            score=80.0,
            confidence=0.70,
            factor_scores={},
            reasons=[]
        )
        db.save_recommendation(record)

        assert db.get_latest_date() == "2024-06-15"

    def test_get_all_dates(self, db):
        """测试获取所有日期"""
        for date in ["2024-01-01", "2024-01-02", "2024-01-03"]:
            record = RecommendationRecord(
                id=None,
                date=date,
                ticker="000001",
                name="股票",
                sector="板块",
                score=80.0,
                confidence=0.70,
                factor_scores={},
                reasons=[]
            )
            db.save_recommendation(record)

        dates = db.get_all_dates()
        assert len(dates) == 3
        assert "2024-01-03" in dates
        assert "2024-01-01" in dates

    def test_delete_by_date(self, db):
        """测试删除指定日期记录"""
        record = RecommendationRecord(
            id=None,
            date="2024-01-01",
            ticker="000001",
            name="股票",
            sector="板块",
            score=80.0,
            confidence=0.70,
            factor_scores={},
            reasons=[]
        )
        db.save_recommendation(record)

        count = db.delete_by_date("2024-01-01")
        assert count == 1
        assert db.get_by_date("2024-01-01") == []

    def test_clear_all(self, db):
        """测试清空所有记录"""
        for i in range(5):
            record = RecommendationRecord(
                id=None,
                date=f"2024-01-{i+1:02d}",
                ticker=f"00000{i}",
                name=f"股票{i}",
                sector="板块",
                score=80.0,
                confidence=0.70,
                factor_scores={},
                reasons=[]
            )
            db.save_recommendation(record)

        count = db.clear_all()
        assert count == 5
        assert len(db.get_history()) == 0


class TestFormatRecordForApi:
    """测试格式化 API 响应"""

    def test_format_record(self):
        """测试格式化单条记录"""
        row = {
            "id": 1,
            "date": "2024-01-01",
            "ticker": "000001",
            "name": "平安银行",
            "sector": "银行",
            "score": 85.5,
            "confidence": 0.75,
            "factor_scores": '{"market": 80, "sector": 90}',
            "reasons": '["板块强势", "资金流入"]',
            "created_at": "2024-01-01 18:00:00"
        }

        result = format_record_for_api(row)

        assert result["date"] == "2024-01-01"
        assert result["ticker"] == "000001"
        assert result["factor_scores"] == {"market": 80, "sector": 90}
        assert result["reasons"] == ["板块强势", "资金流入"]
        assert "id" not in result
        assert "created_at" not in result
