from __future__ import annotations

import importlib
import logging
import math
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import mean, stdev
from typing import Any

_log = logging.getLogger(__name__)

from .cache import DEFAULT_CACHE_DIR, load_json_cache, save_json_cache
from .trading_calendar import AshareTradingCalendar, parse_iso_date
from .models import LiveSnapshotBatch, StockSnapshot
from .notices import NoticeInsight, analyze_notice_rows
from .utils import clip as _clip

_SQRT_252 = math.sqrt(252)


class TushareApiError(RuntimeError):
    """Raised when a Tushare request or transformation fails."""


class TushareDependencyError(TushareApiError):
    """Raised when Tushare is not installed locally."""


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value in ("", None):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_code(ts_code: Any) -> str:
    """Extract 6-digit stock code from ts_code like '000001.SZ' or plain '000001'."""
    if ts_code in ("", None):
        return ""
    text = str(ts_code).strip()
    if "." in text:
        text = text.split(".")[0]
    return text.zfill(6)


def _to_records(frame: Any) -> list[dict]:
    if frame is None:
        return []
    if isinstance(frame, list):
        return frame
    if hasattr(frame, "to_dict"):
        return frame.to_dict("records")
    raise TypeError(f"unsupported tabular object: {type(frame)!r}")


@dataclass(slots=True)
class TushareLiveDataProvider:
    calendar: AshareTradingCalendar | None = None
    ts_api: Any | None = None
    token: str | None = None
    notice_judge: Any | None = None
    cache_dir: Path | None = None
    cache_only: bool = False

    def __post_init__(self) -> None:
        if self.calendar is None:
            self.calendar = AshareTradingCalendar()
        if self.cache_only:
            # Cache-only mode: skip Tushare init; only methods that read from
            # local cache (e.g. build_history_from_cache) are expected to run.
            return
        if self.ts_api is None:
            try:
                ts_module = importlib.import_module("tushare")
            except ModuleNotFoundError as exc:
                raise TushareDependencyError(
                    "Tushare is not installed. Run `python3 -m pip install tushare` before using live-recommend."
                ) from exc
            if self.token is None:
                self.token = os.environ.get("TUSHARE_TOKEN", "")
            if not self.token:
                raise TushareApiError(
                    "Tushare token is required. Set the TUSHARE_TOKEN environment variable or pass --tushare-token."
                )
            self.ts_api = ts_module.pro_api(self.token)

    @classmethod
    def create(
        cls,
        token: str | None = None,
        notice_judge: Any | None = None,
        cache_dir: Path | None = None,
    ) -> TushareLiveDataProvider:
        """Factory that initialises Tushare and tries a ``trade_cal``-backed calendar."""
        try:
            ts_module = importlib.import_module("tushare")
        except ModuleNotFoundError as exc:
            raise TushareDependencyError(
                "Tushare is not installed. Run `python3 -m pip install tushare` before using live-recommend."
            ) from exc
        resolved_token = token or os.environ.get("TUSHARE_TOKEN", "")
        if not resolved_token:
            raise TushareApiError(
                "Tushare token is required. Set the TUSHARE_TOKEN environment variable or pass --tushare-token."
            )
        ts_api = ts_module.pro_api(resolved_token)
        try:
            calendar = AshareTradingCalendar.from_tushare(ts_api, cache_dir=cache_dir)
        except Exception as exc:
            _log.warning("trade_cal fetch failed, using hardcoded calendar: %s", exc)
            calendar = AshareTradingCalendar()
        return cls(
            calendar=calendar,
            ts_api=ts_api,
            token=resolved_token,
            notice_judge=notice_judge,
            cache_dir=cache_dir,
        )

    def build_batch_for_target_date(
        self,
        target_date: str | None = None,
        *,
        as_of_date: str | None = None,
        universe_limit: int | None = None,
    ) -> LiveSnapshotBatch:
        if self.cache_only:
            raise TushareApiError(
                "build_batch_for_target_date requires a live Tushare connection; "
                "this provider was initialised in cache-only mode."
            )
        snapshot_date = self._resolve_snapshot_date(as_of_date)
        expected_target = self.calendar.next_trading_day(snapshot_date)
        if target_date is not None:
            target = self.calendar.ensure_trading_day(target_date, label="target_date")
            if target != expected_target:
                raise TushareApiError(
                    "Live mode only supports recommending the next trading day from the current snapshot. "
                    f"Expected target_date {expected_target.isoformat()}, got {target.isoformat()}."
                )
        else:
            target = expected_target

        snapshots, warnings = self._build_snapshots_for_snapshot_date(snapshot_date, universe_limit=universe_limit)
        if as_of_date is not None and parse_iso_date(as_of_date) != date.today():
            warnings.append("as_of_date only adjusts calendar logic; Tushare returns data for the resolved snapshot date")

        historical = self._build_historical_rotation_snapshots(snapshot_date, n_days=2)
        if historical:
            warnings.append(f"rotation context built from {len(historical)} prior trading day(s)")

        return LiveSnapshotBatch(
            provider="tushare",
            target_date=target.isoformat(),
            feature_trade_date=snapshot_date.isoformat(),
            snapshots=snapshots,
            warnings=warnings,
            historical_snapshots=historical or None,
        )

    # ------------------------------------------------------------------
    # Build historical dataset from local cache (for calibrate)
    # ------------------------------------------------------------------

    def build_history_from_cache(self, min_dates: int = 3) -> dict[str, list[StockSnapshot]]:
        """Build a historical snapshot dataset purely from cached API data.

        Scans ``data/cache/`` for dates that have daily, basic **and** moneyflow
        caches, builds :class:`StockSnapshot` rows for each, and fills in
        1/3/5-day forward returns from the next cached trading days.

        Returns snapshots grouped by ISO trade-date, ready for ``calibrate()``.
        """
        cache_dir = self.cache_dir or DEFAULT_CACHE_DIR
        _YEAR = 365 * 86400

        # --- discover available daily dates ---
        all_daily: dict[str, list[dict]] = {}
        for path in sorted(cache_dir.glob("daily_*.json")):
            ds = path.stem[len("daily_"):]
            if len(ds) != 8:
                continue
            rows = load_json_cache(f"daily_{ds}", max_age_seconds=_YEAR, cache_dir=cache_dir)
            if rows:
                all_daily[ds] = rows

        # --- filter to "complete" dates (daily + basic + moneyflow) ---
        complete_dates: list[str] = []
        for ds in sorted(all_daily):
            has_basic = load_json_cache(f"basic_{ds}", max_age_seconds=_YEAR, cache_dir=cache_dir) is not None
            has_flow = load_json_cache(f"moneyflow_{ds}", max_age_seconds=_YEAR, cache_dir=cache_dir) is not None
            if has_basic and has_flow:
                complete_dates.append(ds)

        if len(complete_dates) < min_dates:
            raise TushareApiError(
                f"Cache has {len(complete_dates)} complete date(s), need >= {min_dates}. "
                "Run live-recommend on more trading days to accumulate data."
            )

        # --- load stock_basic from cache ---
        stock_info_rows = load_json_cache("stock_basic", max_age_seconds=_YEAR, cache_dir=cache_dir)
        if stock_info_rows is None:
            raise TushareApiError("stock_basic not found in cache; run live-recommend at least once")
        stock_info = {_normalize_code(r.get("ts_code")): r for r in stock_info_rows}

        # --- build close-price map from ALL daily caches (for features / forward returns) ---
        all_closes: dict[str, dict[str, float]] = {}
        all_pct_chgs: dict[str, dict[str, float]] = {}
        all_daily_dates = sorted(all_daily)
        for ds in all_daily_dates:
            all_closes[ds] = {
                _normalize_code(r.get("ts_code")): _safe_float(r.get("close"))
                for r in all_daily[ds]
            }
            all_pct_chgs[ds] = {
                _normalize_code(r.get("ts_code")): _safe_float(r.get("pct_chg"))
                for r in all_daily[ds]
            }

        # --- build snapshots per complete date ---
        result: dict[str, list[StockSnapshot]] = {}

        for ds in complete_dates:
            daily_rows = all_daily[ds]
            basic_rows = load_json_cache(f"basic_{ds}", max_age_seconds=_YEAR, cache_dir=cache_dir) or []
            moneyflow_rows = load_json_cache(f"moneyflow_{ds}", max_age_seconds=_YEAR, cache_dir=cache_dir) or []

            basic_map = {_normalize_code(r.get("ts_code")): r for r in basic_rows}
            flow_map = {_normalize_code(r.get("ts_code")): r for r in moneyflow_rows}

            spot = [r for r in daily_rows if self._is_supported_a_share(_normalize_code(r.get("ts_code")))]
            if not spot:
                continue

            industry_groups = self._group_industries(spot, stock_info)
            industry_strength = self._compute_industry_strength(industry_groups, flow_map)
            market_breadth, index_regime = self._market_context(spot)

            date_obj = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
            d5_str = self._trading_days_ago(date_obj, 5).strftime("%Y%m%d")
            d20_str = self._trading_days_ago(date_obj, 20).strftime("%Y%m%d")
            close_5d_map = all_closes.get(d5_str, {})
            close_20d_map = all_closes.get(d20_str, {})

            trade_date_iso = date_obj.isoformat()
            snapshots: list[StockSnapshot] = []
            day_index = all_daily_dates.index(ds)

            for row in spot:
                code = _normalize_code(row.get("ts_code"))
                snap = self._build_snapshot_for_row(
                    row,
                    trade_date_iso=trade_date_iso,
                    stock_info=stock_info,
                    basic_map=basic_map,
                    flow_map=flow_map,
                    industry_strength=industry_strength,
                    market_breadth=market_breadth,
                    index_regime=index_regime,
                    close_5d=close_5d_map.get(code, 0.0),
                    close_20d=close_20d_map.get(code, 0.0),
                    pct_chgs=[
                        all_pct_chgs[hist_ds][code]
                        for hist_ds in all_daily_dates[max(0, day_index - 19):day_index + 1]
                        if code in all_pct_chgs.get(hist_ds, {})
                    ],
                )
                close = _safe_float(row.get("close"))
                forward_returns: list[float] = []
                if close > 0:
                    for offset in range(1, 6):
                        if day_index + offset >= len(all_daily_dates):
                            break
                        future_ds = all_daily_dates[day_index + offset]
                        future_close = all_closes.get(future_ds, {}).get(code)
                        if future_close:
                            forward_returns.append(round((future_close - close) / close * 100, 4))
                if forward_returns:
                    snap.next_day_return = forward_returns[0]
                    if len(forward_returns) >= 3:
                        snap.future_return_3d = forward_returns[2]
                    if len(forward_returns) >= 5:
                        snap.future_return_5d = forward_returns[4]
                        snap.future_max_return_1_5d = max(forward_returns)
                        snap.future_min_return_1_5d = min(forward_returns)
                snapshots.append(snap)

            result[trade_date_iso] = snapshots

        _log.info(
            "built history from cache: %d complete dates, %d total snapshots",
            len(result), sum(len(v) for v in result.values()),
        )
        return result

    def _resolve_snapshot_date(self, as_of_date: str | None) -> date:
        if as_of_date is None:
            base = date.today()
        else:
            base = parse_iso_date(as_of_date)
        return base if self.calendar.is_trading_day(base) else self.calendar.previous_trading_day(base)

    def _trading_days_ago(self, base: date, n: int) -> date:
        result = base
        for _ in range(n):
            result = self.calendar.previous_trading_day(result)
        return result

    def _build_snapshots_for_snapshot_date(
        self,
        snapshot_date: date,
        *,
        universe_limit: int | None = None,
    ) -> tuple[list[StockSnapshot], list[str]]:
        pro = self.ts_api
        date_str = snapshot_date.strftime("%Y%m%d")
        date_5d = self._trading_days_ago(snapshot_date, 5)
        date_20d = self._trading_days_ago(snapshot_date, 20)
        date_5d_str = date_5d.strftime("%Y%m%d")
        date_20d_str = date_20d.strftime("%Y%m%d")

        try:
            daily_rows = _to_records(pro.daily(trade_date=date_str))
            basic_rows = _to_records(pro.daily_basic(
                trade_date=date_str,
                fields="ts_code,volume_ratio,turnover_rate,turnover_rate_f",
            ))
            moneyflow_rows = _to_records(pro.moneyflow(trade_date=date_str))
            stock_info_rows = self._load_stock_basic(pro)
        except Exception as exc:
            raise TushareApiError(f"Tushare data fetch failed: {exc}") from exc

        save_json_cache(f"daily_{date_str}", daily_rows, cache_dir=self.cache_dir)
        save_json_cache(f"basic_{date_str}", basic_rows, cache_dir=self.cache_dir)
        save_json_cache(f"moneyflow_{date_str}", moneyflow_rows, cache_dir=self.cache_dir)

        hist_daily = self._fetch_historical_daily(pro, snapshot_date, daily_rows, date_20d)
        stock_closes, stock_pct_chgs = self._aggregate_history(hist_daily)

        stock_info = {_normalize_code(r.get("ts_code")): r for r in stock_info_rows}
        basic_map = {_normalize_code(r.get("ts_code")): r for r in basic_rows}
        flow_map = {_normalize_code(r.get("ts_code")): r for r in moneyflow_rows}

        spot_records = [r for r in daily_rows if self._is_supported_a_share(_normalize_code(r.get("ts_code")))]
        if universe_limit is not None:
            spot_records = spot_records[:universe_limit]
        if not spot_records:
            raise TushareApiError("Tushare returned no usable A-share daily data")

        industry_groups = self._group_industries(spot_records, stock_info)
        industry_strength = self._compute_industry_strength(industry_groups, flow_map)
        market_breadth, index_regime = self._market_context(spot_records)

        warnings: list[str] = []
        notice_insights = self._notice_insights(snapshot_date, warnings)

        snapshots: list[StockSnapshot] = []
        for row in spot_records:
            code = _normalize_code(row.get("ts_code"))
            snapshots.append(self._build_snapshot_for_row(
                row,
                trade_date_iso=snapshot_date.isoformat(),
                stock_info=stock_info,
                basic_map=basic_map,
                flow_map=flow_map,
                industry_strength=industry_strength,
                market_breadth=market_breadth,
                index_regime=index_regime,
                close_5d=stock_closes.get(code, {}).get(date_5d_str, 0.0),
                close_20d=stock_closes.get(code, {}).get(date_20d_str, 0.0),
                pct_chgs=stock_pct_chgs.get(code),
                notice=notice_insights.get(code),
            ))

        if any(s.sector == "未分类" for s in snapshots):
            warnings.append("some stocks could not be mapped to an industry and were marked as 未分类")
        return snapshots, warnings

    # ------------------------------------------------------------------
    # Data helpers: caching & historical fetch
    # ------------------------------------------------------------------

    def _cached_fetch(self, cache_name: str, fetcher: Any) -> list[dict]:
        """Load from JSON cache or call *fetcher()* and cache the result."""
        cached = load_json_cache(cache_name, max_age_seconds=365 * 86400, cache_dir=self.cache_dir)
        if cached is not None:
            return cached
        try:
            rows = _to_records(fetcher())
        except Exception as exc:
            _log.warning("fetch for cache '%s' failed: %s", cache_name, exc)
            return []
        save_json_cache(cache_name, rows, cache_dir=self.cache_dir)
        return rows

    def _load_stock_basic(self, pro: Any) -> list[dict]:
        cached = load_json_cache("stock_basic", max_age_seconds=30 * 86400, cache_dir=self.cache_dir)
        if cached is not None:
            return cached
        rows = _to_records(pro.stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,name,industry",
        ))
        save_json_cache("stock_basic", rows, cache_dir=self.cache_dir)
        return rows

    def _fetch_historical_daily(
        self,
        pro: Any,
        snapshot_date: date,
        snapshot_daily: list[dict],
        start_date: date,
    ) -> dict[str, list[dict]]:
        """Fetch daily data for every trading day from *start_date* to *snapshot_date*."""
        result: dict[str, list[dict]] = {
            snapshot_date.strftime("%Y%m%d"): snapshot_daily,
        }
        trading_days = self.calendar.trading_days_between(start_date, snapshot_date)
        for td in trading_days:
            td_str = td.strftime("%Y%m%d")
            if td_str in result:
                continue
            cached = load_json_cache(
                f"daily_{td_str}", max_age_seconds=365 * 86400, cache_dir=self.cache_dir,
            )
            if cached is not None:
                result[td_str] = cached
            else:
                try:
                    rows = _to_records(pro.daily(trade_date=td_str))
                except Exception as exc:
                    _log.warning("daily fetch for %s failed, skipping: %s", td_str, exc)
                    continue
                save_json_cache(f"daily_{td_str}", rows, cache_dir=self.cache_dir)
                result[td_str] = rows
        return result

    @staticmethod
    def _aggregate_history(
        hist_daily: dict[str, list[dict]],
    ) -> tuple[dict[str, dict[str, float]], dict[str, list[float]]]:
        """Return per-stock close-by-date mapping and chronological pct_chg series."""
        stock_closes: dict[str, dict[str, float]] = defaultdict(dict)
        stock_pct_chgs: dict[str, list[float]] = defaultdict(list)
        for day_str in sorted(hist_daily):
            for r in hist_daily[day_str]:
                code = _normalize_code(r.get("ts_code"))
                stock_closes[code][day_str] = _safe_float(r.get("close"))
                stock_pct_chgs[code].append(_safe_float(r.get("pct_chg")))
        return dict(stock_closes), dict(stock_pct_chgs)

    # ------------------------------------------------------------------
    # Historical snapshots for sector rotation context
    # ------------------------------------------------------------------

    def _build_historical_rotation_snapshots(
        self,
        snapshot_date: date,
        n_days: int = 2,
    ) -> dict[str, list[StockSnapshot]]:
        """Build lightweight snapshots for *n_days* prior trading days.

        These feed ``build_sector_rotation_contexts`` so that delta-strength
        and phase detection work in live mode.  Notices and 20-day volatility
        are omitted; only fields used by ``rotation.py`` are populated.
        """
        pro = self.ts_api
        stock_info_rows = self._load_stock_basic(pro)
        stock_info = {_normalize_code(r.get("ts_code")): r for r in stock_info_rows}

        result: dict[str, list[StockSnapshot]] = {}
        prev_date = snapshot_date

        for _ in range(n_days):
            prev_date = self.calendar.previous_trading_day(prev_date)
            pd_str = prev_date.strftime("%Y%m%d")
            pd_iso = prev_date.isoformat()

            daily_rows = self._cached_fetch(
                f"daily_{pd_str}", lambda d=pd_str: pro.daily(trade_date=d),
            )
            if not daily_rows:
                continue
            basic_rows = self._cached_fetch(
                f"basic_{pd_str}",
                lambda d=pd_str: pro.daily_basic(
                    trade_date=d, fields="ts_code,volume_ratio,turnover_rate,turnover_rate_f",
                ),
            )
            moneyflow_rows = self._cached_fetch(
                f"moneyflow_{pd_str}", lambda d=pd_str: pro.moneyflow(trade_date=d),
            )

            basic_map = {_normalize_code(r.get("ts_code")): r for r in basic_rows}
            flow_map = {_normalize_code(r.get("ts_code")): r for r in moneyflow_rows}

            spot = [r for r in daily_rows if self._is_supported_a_share(_normalize_code(r.get("ts_code")))]
            if not spot:
                continue

            industry_groups = self._group_industries(spot, stock_info)
            industry_strength = self._compute_industry_strength(industry_groups, flow_map)
            market_breadth, index_regime = self._market_context(spot)

            date_5d = self._trading_days_ago(prev_date, 5)
            d5_str = date_5d.strftime("%Y%m%d")
            daily_5d = self._cached_fetch(
                f"daily_{d5_str}", lambda d=d5_str: pro.daily(trade_date=d),
            )
            close_5d_map = {_normalize_code(r.get("ts_code")): _safe_float(r.get("close")) for r in daily_5d}

            snapshots: list[StockSnapshot] = []
            for row in spot:
                code = _normalize_code(row.get("ts_code"))
                snapshots.append(self._build_snapshot_for_row(
                    row,
                    trade_date_iso=pd_iso,
                    stock_info=stock_info,
                    basic_map=basic_map,
                    flow_map=flow_map,
                    industry_strength=industry_strength,
                    market_breadth=market_breadth,
                    index_regime=index_regime,
                    close_5d=close_5d_map.get(code, 0.0),
                    catalyst_signal=0.0,
                ))

            result[pd_iso] = snapshots
        return result

    # ------------------------------------------------------------------
    # Shared snapshot construction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _market_context(spot_records: list[dict]) -> tuple[float, float]:
        """Return ``(market_breadth, index_regime)`` for a day's A-share rows."""
        breadth = sum(1 for r in spot_records if _safe_float(r.get("pct_chg")) > 0) / len(spot_records)
        avg_pct = mean(_safe_float(r.get("pct_chg")) for r in spot_records)
        regime = _clip(avg_pct / 2.5, -1.0, 1.0)
        return breadth, regime

    def _group_industries(
        self,
        spot_records: list[dict],
        stock_info: dict[str, dict],
    ) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in spot_records:
            code = _normalize_code(row.get("ts_code"))
            info = stock_info.get(code, {})
            sector = str(info.get("industry") or "未分类")
            groups[sector].append(row)
        return groups

    @staticmethod
    def _stock_fund_flow_pct(flow: dict, amount: float) -> float:
        """Main-force net flow as pct of daily turnover (万元→千元 aligned)."""
        buy_lg = _safe_float(flow.get("buy_lg_amount"))
        buy_elg = _safe_float(flow.get("buy_elg_amount"))
        sell_lg = _safe_float(flow.get("sell_lg_amount"))
        sell_elg = _safe_float(flow.get("sell_elg_amount"))
        net_main = (buy_lg + buy_elg) - (sell_lg + sell_elg)
        return (net_main * 10 / amount * 100) if amount > 0 else 0.0

    def _build_snapshot_for_row(
        self,
        row: dict,
        *,
        trade_date_iso: str,
        stock_info: dict[str, dict],
        basic_map: dict[str, dict],
        flow_map: dict[str, dict],
        industry_strength: dict[str, float],
        market_breadth: float,
        index_regime: float,
        close_5d: float = 0.0,
        close_20d: float = 0.0,
        pct_chgs: list[float] | None = None,
        catalyst_signal: float | None = None,
        notice: NoticeInsight | None = None,
    ) -> StockSnapshot:
        """Construct a single :class:`StockSnapshot` from a daily row and lookup maps."""
        code = _normalize_code(row.get("ts_code"))
        info = stock_info.get(code, {})
        name = str(info.get("name") or "")
        sector = str(info.get("industry") or "未分类")
        basic = basic_map.get(code, {})
        flow = flow_map.get(code, {})

        close = _safe_float(row.get("close"))
        pre_close = _safe_float(row.get("pre_close"))
        high = _safe_float(row.get("high"))
        low = _safe_float(row.get("low"))
        amount = _safe_float(row.get("amount"))

        fund_flow_pct = self._stock_fund_flow_pct(flow, amount)
        return_5d = ((close - close_5d) / close_5d * 100) if close_5d > 0 else 0.0
        return_20d = ((close - close_20d) / close_20d * 100) if close_20d > 0 else 0.0
        amplitude = ((high - low) / pre_close * 100) if pre_close > 0 else 0.0

        if pct_chgs is not None and len(pct_chgs) >= 5:
            volatility_20d_val = stdev(pct_chgs) * _SQRT_252
        else:
            volatility_20d_val = max(
                amplitude * 2.5, abs(return_5d) * 1.2, abs(return_20d) * 0.9,
            )
        recent_limit_up_days = self._trailing_near_limit_up_days(pct_chgs)

        if notice is None:
            notice = NoticeInsight(notice_count=0, bias=0.0, earnings_signal=0.0, summary="")
        if catalyst_signal is None:
            catalyst_signal = self._catalyst_signal(
                _safe_float(row.get("pct_chg")), fund_flow_pct, notice.bias,
            )

        return StockSnapshot(
            trade_date=trade_date_iso,
            ticker=code,
            name=name,
            sector=sector,
            board_strength=industry_strength.get(sector, 50.0),
            catalyst_signal=catalyst_signal,
            earnings_signal=notice.earnings_signal,
            return_5d=round(return_5d, 4),
            return_20d=round(return_20d, 4),
            volume_ratio=_safe_float(basic.get("volume_ratio"), 1.0),
            turnover_rate=_safe_float(
                basic.get("turnover_rate_f") or basic.get("turnover_rate"),
            ),
            main_fund_flow_pct=round(fund_flow_pct, 4),
            market_breadth=market_breadth,
            index_regime=index_regime,
            st_flag=1 if self._is_st_name(name) else 0,
            volatility_20d=round(volatility_20d_val, 3),
            intraday_amplitude=round(amplitude, 4),
            recent_limit_up_days=recent_limit_up_days,
            notice_count=notice.notice_count,
            notice_bias=notice.bias,
            notice_summary=notice.summary,
            next_day_return=None,
        )

    @staticmethod
    def _trailing_near_limit_up_days(pct_chgs: list[float] | None) -> int:
        if not pct_chgs:
            return 0
        count = 0
        for pct in reversed(pct_chgs):
            if pct >= 8.0:
                count += 1
            else:
                break
        return count

    # ------------------------------------------------------------------
    # Industry strength (computed bottom-up from individual stocks)
    # ------------------------------------------------------------------

    def _compute_industry_strength(
        self,
        industry_groups: dict[str, list[dict]],
        flow_map: dict[str, dict],
    ) -> dict[str, float]:
        raw_scores: dict[str, float] = {}
        for sector, rows in industry_groups.items():
            if not sector or sector == "未分类":
                continue
            pct_changes = [_safe_float(r.get("pct_chg")) for r in rows]
            avg_pct = mean(pct_changes) if pct_changes else 0.0
            rise = sum(1 for p in pct_changes if p > 0)
            fall = sum(1 for p in pct_changes if p < 0)
            breadth = rise / (rise + fall) if rise + fall > 0 else 0.5

            net_main_total = 0.0
            total_amount = 0.0
            for r in rows:
                code = _normalize_code(r.get("ts_code"))
                flow = flow_map.get(code, {})
                net_main_total += (
                    _safe_float(flow.get("buy_lg_amount"))
                    + _safe_float(flow.get("buy_elg_amount"))
                    - _safe_float(flow.get("sell_lg_amount"))
                    - _safe_float(flow.get("sell_elg_amount"))
                )
                total_amount += _safe_float(r.get("amount"))
            sector_flow_pct = (net_main_total * 10 / total_amount * 100) if total_amount > 0 else 0.0

            raw_scores[sector] = (
                avg_pct * 1.3
                + (breadth - 0.5) * 10.0
                + sector_flow_pct * 0.5
            )

        ordered = sorted(raw_scores.items(), key=lambda item: item[1])
        if not ordered:
            return {}
        if len(ordered) == 1:
            return {ordered[0][0]: 50.0}

        strengths: dict[str, float] = {}
        denominator = len(ordered) - 1
        for rank, (sector, _) in enumerate(ordered):
            percentile = rank / denominator
            strengths[sector] = round(20.0 + percentile * 80.0, 2)
        return strengths

    # ------------------------------------------------------------------
    # Catalyst signal
    # ------------------------------------------------------------------

    def _catalyst_signal(self, pct_chg: float, main_fund_flow_pct: float, notice_bias: float) -> float:
        pct_score = _clip((pct_chg + 4.0) / 14.0, 0.0, 1.0)
        fund_score = _clip((main_fund_flow_pct + 5.0) / 15.0, 0.0, 1.0)
        notice_score = _clip((notice_bias + 1.0) / 2.0, 0.0, 1.0)
        return round(0.40 * pct_score + 0.35 * fund_score + 0.25 * notice_score, 4)

    # ------------------------------------------------------------------
    # Notice / announcement analysis
    # ------------------------------------------------------------------

    def _notice_insights(self, snapshot_date: date, warnings: list[str]) -> dict[str, NoticeInsight]:
        pro = self.ts_api
        date_str = snapshot_date.strftime("%Y%m%d")
        try:
            rows = _to_records(pro.anns_d(ann_date=date_str))
        except Exception as exc:
            warnings.append(f"notice analysis unavailable: {exc}")
            return {}

        translated = [
            {
                "代码": _normalize_code(row.get("ts_code")),
                "名称": row.get("name", ""),
                "公告标题": row.get("title", ""),
                "公告类型": "",
                "公告日期": row.get("ann_date", ""),
            }
            for row in rows
        ]
        rule_insights = analyze_notice_rows(translated)
        if self.notice_judge is None:
            return rule_insights

        from .notices import merge_llm_notice_insights, select_focus_notice_rows

        focus_rows = select_focus_notice_rows(translated)
        if not focus_rows:
            warnings.append("llm notice judge enabled but no high-priority notices passed the rule screen")
            return rule_insights
        try:
            llm_insights = self.notice_judge.judge(focus_rows)
        except Exception as exc:
            warnings.append(f"llm notice judge unavailable: {exc}")
            return rule_insights
        warnings.append(f"llm notice judge reviewed {len(llm_insights)} stock notice groups after rule screening")
        return merge_llm_notice_insights(rule_insights, llm_insights)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _is_st_name(self, name: str) -> bool:
        normalized = name.upper().replace(" ", "")
        return normalized.startswith(("ST", "*ST", "S*ST"))

    def _is_supported_a_share(self, code: str) -> bool:
        return code.startswith(("000", "001", "002", "003", "600", "601", "603", "605"))


def batch_to_serializable(batch: LiveSnapshotBatch) -> dict:
    return {
        "provider": batch.provider,
        "target_date": batch.target_date,
        "feature_trade_date": batch.feature_trade_date,
        "warnings": batch.warnings,
        "stock_count": len(batch.snapshots),
    }
