"""数值与日期工具。"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_div(numerator: float, denominator: float, default: float | None = None) -> float | None:
    if denominator == 0:
        return default
    return numerator / denominator


def round_or_none(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def pct_change(current: float | None, previous: float | None) -> float | None:
    """返回百分比变化（例如 0.05 表示 +5%）。"""
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / abs(previous)


def basis_points(current: float, previous: float) -> float:
    """两个百分数点位之间的基差数（1bp = 0.01 个百分点）。"""
    return round((current - previous) * 100, 2)


def interpolate(x: float, x0: float, y0: float, x1: float, y1: float) -> float:
    if x1 == x0:
        return y0
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def today_iso() -> str:
    return date.today().isoformat()


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def parse_iso(value: str) -> date:
    return date.fromisoformat(value[:10])


def business_days(start: date, end: date) -> list[date]:
    """含首尾的工作日（周一至周五，不含美国节假日）。"""
    days: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()
