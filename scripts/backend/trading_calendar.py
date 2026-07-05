from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable


def _expand_closed_ranges(ranges: list[tuple[str, str]]) -> set[date]:
    closed_dates: set[date] = set()
    for start_str, end_str in ranges:
        start = date.fromisoformat(start_str)
        end = date.fromisoformat(end_str)
        cursor = start
        while cursor <= end:
            closed_dates.add(cursor)
            cursor += timedelta(days=1)
    return closed_dates


# Official 2026 A-share holiday schedule published by the Shanghai Stock Exchange:
# https://www.sse.com.cn/disclosure/dealinstruc/closed/
OFFICIAL_CLOSED_DATES_2026 = _expand_closed_ranges(
    [
        ("2026-01-01", "2026-01-03"),
        ("2026-02-15", "2026-02-23"),
        ("2026-04-04", "2026-04-06"),
        ("2026-05-01", "2026-05-05"),
        ("2026-06-19", "2026-06-21"),
        ("2026-09-25", "2026-09-27"),
        ("2026-10-01", "2026-10-07"),
    ]
)

_MAX_SCAN_DAYS = 365


def parse_iso_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return datetime.strptime(value, "%Y-%m-%d").date()


class AshareTradingCalendar:
    """A-share trading calendar with optional Tushare ``trade_cal`` backend."""

    def __init__(
        self,
        closed_dates: Iterable[date] | None = None,
        *,
        trading_days: Iterable[date] | None = None,
    ) -> None:
        if trading_days is not None:
            self._trading_days: frozenset[date] | None = frozenset(trading_days)
            self._closed_dates: set[date] | None = None
        else:
            self._trading_days = None
            self._closed_dates = set(closed_dates or OFFICIAL_CLOSED_DATES_2026)

    @property
    def is_tushare_backed(self) -> bool:
        return self._trading_days is not None

    @classmethod
    def from_tushare(
        cls,
        ts_api: Any,
        *,
        cache_dir: Any | None = None,
    ) -> AshareTradingCalendar:
        """Build a calendar from Tushare ``trade_cal``, with local JSON cache."""
        from .cache import load_json_cache, save_json_cache
        from pathlib import Path

        cache_path = Path(cache_dir) if cache_dir is not None else None
        cache_name = "trade_cal"
        max_age = 90 * 86400

        cached = load_json_cache(cache_name, max_age_seconds=max_age, cache_dir=cache_path)
        if cached is not None:
            days = [
                datetime.strptime(str(r["cal_date"]), "%Y%m%d").date()
                for r in cached
                if r.get("is_open") in (1, "1", True)
            ]
            return cls(trading_days=days)

        current_year = date.today().year
        start = f"{current_year - 1}0101"
        end = f"{current_year + 1}1231"
        frame = ts_api.trade_cal(exchange="SSE", start_date=start, end_date=end)

        if hasattr(frame, "to_dict"):
            records: list[dict] = frame.to_dict("records")
        elif isinstance(frame, list):
            records = frame
        else:
            raise TypeError(f"unexpected trade_cal result type: {type(frame)!r}")

        save_json_cache(cache_name, records, cache_dir=cache_path)

        days = [
            datetime.strptime(str(r["cal_date"]), "%Y%m%d").date()
            for r in records
            if r.get("is_open") in (1, "1", True)
        ]
        return cls(trading_days=days)

    # ------------------------------------------------------------------

    def is_trading_day(self, value: str | date) -> bool:
        day = parse_iso_date(value)
        if self._trading_days is not None:
            return day in self._trading_days
        if day.weekday() >= 5:
            return False
        return day not in self._closed_dates  # type: ignore[operator]

    def ensure_trading_day(self, value: str | date, *, label: str = "date") -> date:
        day = parse_iso_date(value)
        if not self.is_trading_day(day):
            raise ValueError(f"{label} {day.isoformat()} is not a valid A-share trading day")
        return day

    def previous_trading_day(self, value: str | date) -> date:
        day = parse_iso_date(value) - timedelta(days=1)
        for _ in range(_MAX_SCAN_DAYS):
            if self.is_trading_day(day):
                return day
            day -= timedelta(days=1)
        raise ValueError(f"no trading day found within {_MAX_SCAN_DAYS} days before {parse_iso_date(value)}")

    def next_trading_day(self, value: str | date) -> date:
        day = parse_iso_date(value) + timedelta(days=1)
        for _ in range(_MAX_SCAN_DAYS):
            if self.is_trading_day(day):
                return day
            day += timedelta(days=1)
        raise ValueError(f"no trading day found within {_MAX_SCAN_DAYS} days after {parse_iso_date(value)}")

    def trading_days_between(self, start: str | date, end: str | date) -> list[date]:
        """Return all trading days from *start* to *end* inclusive, chronologically."""
        s = parse_iso_date(start)
        e = parse_iso_date(end)
        days: list[date] = []
        current = s
        while current <= e:
            if self.is_trading_day(current):
                days.append(current)
            current += timedelta(days=1)
        return days

    def latest_available_trading_day(self, values: Iterable[str]) -> str:
        parsed = sorted(parse_iso_date(value) for value in values)
        if not parsed:
            raise ValueError("input data does not contain any trade dates")
        latest = parsed[-1]
        self.ensure_trading_day(latest, label="latest trade_date in input")
        return latest.isoformat()
