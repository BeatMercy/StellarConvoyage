"""FRED 数据源（无需 API Key 的 CSV 端点）。

    https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=2018-01-01

该端点可能在某些网络环境下不可达（例如仅允许特定出口），
上层同步器会按顺序降级到美国财政部 / 纽约联储。
"""

from __future__ import annotations

from urllib.parse import quote

from ..config import FRED_TIMEOUT
from ..utils.net import HttpFetchError, fetch_text

FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={start}"


def fetch_series(series_code: str, start: str, *, timeout: float | None = None) -> list[tuple[str, float]]:
    url = FRED_CSV_URL.format(series=quote(series_code), start=start)
    text = fetch_text(url, timeout=timeout or FRED_TIMEOUT)
    points: list[tuple[str, float]] = []
    for line in text.splitlines()[1:]:
        parts = line.split(",")
        if len(parts) < 2:
            continue
        day = parts[0].strip()
        raw = parts[1].strip()
        if not day or raw in {"", ".", "NA", "null"}:
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        if day >= start:
            points.append((day, value))
    if not points:
        raise HttpFetchError(url, "FRED 返回空数据")
    return points
