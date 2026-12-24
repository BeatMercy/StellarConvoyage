"""指南针 0AMV（活跃市值 / 活筹指数）截图数字化数据。

数据由用户提供的指南针日 K 截图反推：
  * 坐标轴数值：274000 / 245800 / 217600 / 189400 / 161200
  * 可见日期标签：2026-01-06 … 2026-11-11；按 211 个交易日对齐到
    2025-12-30 … 2026-11-16
  * 共 211 个交易日，收盘序列；与公开复刻项目的 64 日官方读数对比，
    收盘 MAE 约 784 点（约 0.38%）。

该数据不是指南针官方数据接口，精度与完整性有限；来源在系统中标记为
compass_screenshot，禁止当作官方实时行情使用。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..utils.errors import DataSourceError

CSV_PATH = Path(__file__).with_name("amv_digitized.csv")
MODEL_CSV_PATH = Path(__file__).with_name("amv_model_daily.csv")
MODEL_FIT_PATH = Path(__file__).with_name("amv_model_fit.json")
OHLC_SCREENSHOT_PATH = Path(__file__).with_name("amv_digitized_ohlc.csv")
OHLC_MODEL_PATH = Path(__file__).with_name("amv_model_ohlc.csv")


def load_points() -> list[tuple[str, float]]:
    if not CSV_PATH.exists():
        raise DataSourceError("0AMV 数据文件不存在", details={"path": str(CSV_PATH)})
    points: list[tuple[str, float]] = []
    with CSV_PATH.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            day = (row.get("date") or "").strip()
            raw = (row.get("close") or "").strip()
            if not day or not raw:
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            if value <= 0:
                continue
            points.append((day, value))
    if len(points) < 100:
        raise DataSourceError("0AMV 数据不足", details={"count": len(points)})
    points.sort(key=lambda item: item[0])
    return points


def meta() -> dict:
    points = load_points()
    return {
        "count": len(points),
        "first": points[0][0],
        "last": points[-1][0],
        "source": "compass_screenshot",
        "sourceLabel": "指南针截图数字化",
    }


def load_model_points() -> list[tuple[str, float]]:
    """全 A 股活跃筹码池重建的 0AMV 日序列（2010 至今）。"""
    if not MODEL_CSV_PATH.exists():
        raise DataSourceError("0AMV 全A重建数据文件不存在", details={"path": str(MODEL_CSV_PATH)})
    points: list[tuple[str, float]] = []
    with MODEL_CSV_PATH.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            day = (row.get("date") or "").strip()
            raw = (row.get("value") or "").strip()
            if not day or not raw:
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            if value <= 0:
                continue
            points.append((day, value))
    if len(points) < 1000:
        raise DataSourceError("0AMV 全A重建数据不足", details={"count": len(points)})
    points.sort(key=lambda item: item[0])
    return points


def load_fit() -> dict | None:
    if not MODEL_FIT_PATH.exists():
        return None
    try:
        return json.loads(MODEL_FIT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def model_meta() -> dict:
    points = load_model_points()
    fit = load_fit() or {}
    return {
        "count": len(points),
        "first": points[0][0],
        "last": points[-1][0],
        "source": "eastmoney_all_a",
        "sourceLabel": "东财全A重建",
        "train": fit.get("train"),
        "test": fit.get("test"),
        "validation": fit.get("validation"),
    }


def clean_ohlc(
    rows: list[tuple[str, float, float, float, float]],
    wick_ratio: float = 0.15,
    wick_floor: float = 0.001,
) -> list[tuple[str, float, float, float, float]]:
    """重建截图期的上下影线，去掉数字化带来的大误差。

    截图逐像素反推时，影线很容易吃到相邻 K 线或均线的像素，出现 10%~20% 的假影线。
    这里保留收盘/开盘与实体，只把单侧影线截断到「实体 × 15% + 价格 × 0.1%」以内；
    小于该上限的真实短影线原样保留，因此不会把 K 线压成光头光脚。
    """
    cleaned: list[tuple[str, float, float, float, float]] = []
    for day, open_v, high_v, low_v, close_v in rows:
        top = max(open_v, close_v)
        bottom = min(open_v, close_v)
        limit = (top - bottom) * wick_ratio + close_v * wick_floor
        high = max(top, min(high_v, top + limit))
        low = min(bottom, max(low_v, bottom - limit))
        cleaned.append(
            (
                day,
                round(open_v, 2),
                round(high, 2),
                round(low, 2),
                round(close_v, 2),
            )
        )
    return cleaned


def load_ohlc(kind: str = "screenshot") -> list[tuple[str, float, float, float, float]]:
    """读取 0AMV 日 K OHLC；kind = screenshot | model。"""
    path = OHLC_SCREENSHOT_PATH if kind == "screenshot" else OHLC_MODEL_PATH
    minimum = 100 if kind == "screenshot" else 1000
    if not path.exists():
        raise DataSourceError("0AMV K 线数据文件不存在", details={"path": str(path), "kind": kind})
    rows: list[tuple[str, float, float, float, float]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            day = (row.get("date") or "").strip()
            if not day:
                continue
            try:
                open_v = float(row.get("open") or 0)
                high_v = float(row.get("high") or 0)
                low_v = float(row.get("low") or 0)
                close_v = float(row.get("close") or 0)
            except ValueError:
                continue
            if min(open_v, high_v, low_v, close_v) <= 0:
                continue
            high_v = max(high_v, open_v, close_v)
            low_v = min(low_v, open_v, close_v)
            rows.append((day, open_v, high_v, low_v, close_v))
    if len(rows) < minimum:
        raise DataSourceError("0AMV K 线数据不足", details={"count": len(rows), "kind": kind})
    rows.sort(key=lambda item: item[0])
    return clean_ohlc(rows)
