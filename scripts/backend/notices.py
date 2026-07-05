from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .utils import clip as _clip


POSITIVE_KEYWORDS = {
    "中标": 0.35,
    "签订": 0.20,
    "订单": 0.20,
    "回购": 0.28,
    "增持": 0.28,
    "战略合作": 0.18,
    "合作框架": 0.12,
    "获批": 0.22,
    "通过": 0.10,
    "解除质押": 0.18,
    "分红": 0.18,
    "预增": 0.32,
    "扭亏": 0.35,
}

NEGATIVE_KEYWORDS = {
    "减持": -0.35,
    "终止": -0.30,
    "问询": -0.18,
    "监管": -0.25,
    "立案": -0.45,
    "处罚": -0.42,
    "诉讼": -0.28,
    "冻结": -0.22,
    "解禁": -0.25,
    "质押": -0.14,
    "风险提示": -0.20,
    "退市": -0.60,
    "预减": -0.30,
    "首亏": -0.40,
    "续亏": -0.35,
    "亏损": -0.25,
    "下修": -0.28,
}

EARNINGS_POSITIVE_KEYWORDS = {
    "业绩预增": 0.65,
    "预增": 0.35,
    "扭亏": 0.55,
    "业绩快报": 0.20,
    "年报": 0.08,
    "季报": 0.05,
}

EARNINGS_NEGATIVE_KEYWORDS = {
    "业绩预减": -0.65,
    "预减": -0.35,
    "首亏": -0.75,
    "续亏": -0.65,
    "亏损": -0.45,
    "下修": -0.28,
}


@dataclass(slots=True)
class NoticeInsight:
    notice_count: int
    bias: float
    earnings_signal: float
    summary: str


@dataclass(slots=True)
class LLMNoticeInsight:
    ticker: str
    bias: float
    earnings_signal: float
    summary: str
    confidence: float


def analyze_notice_rows(rows: Iterable[dict], *, max_titles: int = 3) -> dict[str, NoticeInsight]:
    grouped: dict[str, list[tuple[str, str]]] = {}
    for row in rows:
        code = _normalize_code(row.get("代码"))
        if not code:
            continue
        title = str(row.get("公告标题") or "").strip()
        notice_type = str(row.get("公告类型") or "").strip()
        grouped.setdefault(code, []).append((title, notice_type))

    insights: dict[str, NoticeInsight] = {}
    for code, notices in grouped.items():
        bias = 0.0
        earnings = 0.0
        tags: list[str] = []

        for title, notice_type in notices:
            bias += _keyword_score(title, POSITIVE_KEYWORDS)
            bias += _keyword_score(title, NEGATIVE_KEYWORDS)
            bias += _type_bias(notice_type)
            earnings += _keyword_score(title, EARNINGS_POSITIVE_KEYWORDS)
            earnings += _keyword_score(title, EARNINGS_NEGATIVE_KEYWORDS)
            tag = _summarize_title(title)
            if tag and tag not in tags:
                tags.append(tag)

        insights[code] = NoticeInsight(
            notice_count=len(notices),
            bias=_clip(bias, -1.0, 1.0),
            earnings_signal=_clip(earnings, -1.0, 1.0),
            summary="; ".join(tags[:max_titles]),
        )
    return insights


def select_focus_notice_rows(
    rows: Iterable[dict],
    *,
    min_abs_score: float = 0.25,
    max_codes: int = 40,
    max_titles_per_code: int = 3,
) -> dict[str, list[dict]]:
    grouped: dict[str, list[tuple[float, dict]]] = {}
    for row in rows:
        code = _normalize_code(row.get("代码"))
        if not code:
            continue
        title = str(row.get("公告标题") or "").strip()
        notice_type = str(row.get("公告类型") or "").strip()
        score = _rule_score(title, notice_type)
        if abs(score) < min_abs_score:
            continue
        grouped.setdefault(code, []).append(
            (
                abs(score),
                {
                    "ticker": code,
                    "name": str(row.get("名称") or "").strip(),
                    "title": title,
                    "notice_type": notice_type,
                    "notice_date": str(row.get("公告日期") or "").strip(),
                    "rule_score": round(score, 3),
                },
            )
        )

    ranked_codes = sorted(
        grouped,
        key=lambda code: max(item[0] for item in grouped[code]),
        reverse=True,
    )[:max_codes]

    selected: dict[str, list[dict]] = {}
    for code in ranked_codes:
        ordered = sorted(grouped[code], key=lambda item: item[0], reverse=True)
        selected[code] = [row for _, row in ordered[:max_titles_per_code]]
    return selected


def merge_llm_notice_insights(
    rule_insights: dict[str, NoticeInsight],
    llm_insights: dict[str, LLMNoticeInsight],
) -> dict[str, NoticeInsight]:
    merged = dict(rule_insights)
    for code, llm in llm_insights.items():
        base = merged.get(code, NoticeInsight(notice_count=0, bias=0.0, earnings_signal=0.0, summary=""))
        merged[code] = NoticeInsight(
            notice_count=base.notice_count,
            bias=_clip(base.bias * 0.4 + llm.bias * 0.6, -1.0, 1.0),
            earnings_signal=_clip(base.earnings_signal * 0.4 + llm.earnings_signal * 0.6, -1.0, 1.0),
            summary=llm.summary or base.summary,
        )
    return merged


def _normalize_code(value) -> str:
    if value in ("", None):
        return ""
    text = str(value).strip()
    if "." in text:
        text = text.split(".")[0]
    return text.zfill(6)


def _keyword_score(title: str, score_map: dict[str, float]) -> float:
    return sum(score for keyword, score in score_map.items() if keyword in title)


def _rule_score(title: str, notice_type: str) -> float:
    return _keyword_score(title, POSITIVE_KEYWORDS) + _keyword_score(title, NEGATIVE_KEYWORDS) + _type_bias(notice_type)


def _type_bias(notice_type: str) -> float:
    mapping = {
        "重大事项": 0.10,
        "资产重组": 0.15,
        "财务报告": 0.05,
        "风险提示": -0.20,
        "持股变动": -0.06,
        "融资公告": -0.04,
    }
    return mapping.get(notice_type, 0.0)


def _summarize_title(title: str) -> str:
    for keyword in (
        "业绩预增",
        "业绩预减",
        "中标",
        "签订",
        "回购",
        "增持",
        "减持",
        "解禁",
        "诉讼",
        "立案",
        "监管",
        "问询",
        "扭亏",
        "亏损",
        "终止",
    ):
        if keyword in title:
            return keyword
    return title[:18] if title else ""
