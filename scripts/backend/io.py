from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Dict, Iterable, List

from .models import StockSnapshot


_REQUIRED_COLUMNS = {"trade_date", "ticker", "name", "sector"}


def _as_float(row: dict, key: str, default: float = 0.0) -> float:
    value = row.get(key, "")
    if value in ("", None):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"column '{key}' has non-numeric value {value!r} in row with ticker={row.get('ticker', '?')}")


def _as_optional_float(row: dict, key: str) -> float | None:
    value = row.get(key, "")
    if value in ("", None):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"column '{key}' has non-numeric value {value!r} in row with ticker={row.get('ticker', '?')}")


def load_snapshots(path: str | Path) -> List[StockSnapshot]:
    csv_path = Path(path)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is not None:
            missing = _REQUIRED_COLUMNS - set(reader.fieldnames)
            if missing:
                raise KeyError(f"CSV is missing required columns: {', '.join(sorted(missing))}")
        snapshots = [
            StockSnapshot(
                trade_date=row["trade_date"],
                ticker=row["ticker"],
                name=row["name"],
                sector=row["sector"],
                board_strength=_as_float(row, "board_strength"),
                catalyst_signal=_as_float(row, "catalyst_signal"),
                earnings_signal=_as_float(row, "earnings_signal"),
                return_5d=_as_float(row, "return_5d"),
                return_20d=_as_float(row, "return_20d"),
                volume_ratio=_as_float(row, "volume_ratio"),
                turnover_rate=_as_float(row, "turnover_rate"),
                main_fund_flow_pct=_as_float(row, "main_fund_flow_pct"),
                market_breadth=_as_float(row, "market_breadth"),
                index_regime=_as_float(row, "index_regime"),
                st_flag=int(_as_float(row, "st_flag")),
                volatility_20d=_as_float(row, "volatility_20d"),
                intraday_amplitude=_as_float(row, "intraday_amplitude"),
                recent_limit_up_days=int(_as_float(row, "recent_limit_up_days")),
                notice_count=int(_as_float(row, "notice_count")),
                notice_bias=_as_float(row, "notice_bias"),
                notice_summary=row.get("notice_summary", ""),
                next_day_return=_as_optional_float(row, "next_day_return"),
                future_return_3d=_as_optional_float(row, "future_return_3d"),
                future_return_5d=_as_optional_float(row, "future_return_5d"),
                future_max_return_1_5d=_as_optional_float(row, "future_max_return_1_5d"),
                future_min_return_1_5d=_as_optional_float(row, "future_min_return_1_5d"),
            )
            for row in reader
        ]
    return snapshots


def group_by_trade_date(snapshots: Iterable[StockSnapshot]) -> Dict[str, List[StockSnapshot]]:
    grouped: Dict[str, List[StockSnapshot]] = defaultdict(list)
    for snapshot in snapshots:
        grouped[snapshot.trade_date].append(snapshot)
    return dict(sorted(grouped.items()))


def save_snapshots(path: str | Path, snapshots: Iterable[StockSnapshot]) -> None:
    snapshot_list = list(snapshots)
    csv_path = Path(path)
    if not snapshot_list:
        raise ValueError("cannot save an empty snapshot list")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(asdict(snapshot_list[0]).keys()))
        writer.writeheader()
        for snapshot in snapshot_list:
            writer.writerow(asdict(snapshot))
