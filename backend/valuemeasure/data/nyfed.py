"""纽约联储公开市场操作数据（EFFR），作为 FRED DFF 的降级数据源。"""

from __future__ import annotations

import json

from ..config import HTTP_TIMEOUT
from ..utils.net import HttpFetchError, fetch_text

NYFED_EFFR_URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/{limit}.json"
MAX_LIMIT = 500


def fetch_effr(limit: int = MAX_LIMIT, *, timeout: float | None = None) -> list[tuple[str, float]]:
    limit = max(1, min(limit, MAX_LIMIT))
    url = NYFED_EFFR_URL.format(limit=limit)
    text = fetch_text(url, timeout=timeout or HTTP_TIMEOUT)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HttpFetchError(url, f"纽约联储返回非 JSON：{text[:80]}") from exc
    rates = payload.get("refRates") or []
    points: list[tuple[str, float]] = []
    for item in rates:
        day = item.get("effectiveDate")
        raw = item.get("percentRate")
        if not day or raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        points.append((str(day)[:10], value))
    if not points:
        raise HttpFetchError(url, "纽约联储返回空数据")
    points.sort(key=lambda item: item[0])
    return points
