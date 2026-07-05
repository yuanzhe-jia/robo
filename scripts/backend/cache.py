from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "cache"


def load_json_cache(
    name: str,
    max_age_seconds: int = 7 * 86400,
    cache_dir: Path | None = None,
) -> list[dict[str, Any]] | None:
    path = (cache_dir or DEFAULT_CACHE_DIR) / f"{name}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if time.time() - data.get("_ts", 0) > max_age_seconds:
        return None
    return data.get("records")


def save_json_cache(
    name: str,
    records: list[dict[str, Any]],
    cache_dir: Path | None = None,
) -> None:
    directory = cache_dir or DEFAULT_CACHE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.json"
    payload = {"_ts": time.time(), "records": records}
    path.write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8",
    )
