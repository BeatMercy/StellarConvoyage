"""K线长期归档：把每日 K 线按标的、按年份落成独立 CSV 文件。

定位：SQLite 的 candles 表是「热数据」（读写快、服务当前功能），本目录是
「长期档案」（独立管理、无限累计、可导出、可统计回测）。

设计要点：
  * 目录结构：<root>/<kind>/<code>/<year>.csv，例如
    klines/stock/600519/2026.csv、klines/series/AMV/2026.csv；
  * 只追加不截断：新年份自动新建文件，历史年份文件永不删除；
  * 改写保护：同一日期只在「最近 N 个交易日」内允许被刷新，
    更早的历史保持首次落库的数值，保证历史回测可复现；
  * 纯标准库实现：CSV / pathlib / os.replace，不引入新依赖。
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import os
import re
import threading
from pathlib import Path
from typing import Iterable, Sequence

from ..config import (
    DATA_DIR,
    KLINE_ARCHIVE_ENABLED,
    KLINE_ARCHIVE_REVISION_WINDOW,
)

HEADER = ["date", "open", "high", "low", "close", "volume", "source"]
_SAFE = re.compile(r"[^0-9A-Za-z_.-]+")
_LOCK = threading.Lock()

KIND_BY_PREFIX = {
    "STK:": "stock",
    "PERP:": "perp",
    "IDX:": "index",
}

# 只有真实行情源可以进入长期档案：演示序列（demo）与测试数据（test）
# 一律不进档案，避免污染历史统计与回测。
ARCHIVE_SOURCES = frozenset(
    {
        "eastmoney",
        "tencent",
        "compass_screenshot",
        "manual_snapshot",
        "eastmoney_sync",
        "tencent_sync",
        "eastmoney_all_a",
        "tencent_all_a",
    }
)


def is_archivable(source: str | None) -> bool:
    """该来源的 K 线是否可以进长期档案。"""
    return str(source or "").strip().lower() in ARCHIVE_SOURCES


def _default_root() -> Path:
    return Path(DATA_DIR) / "klines"


def _kind_and_code(series_id: str) -> tuple[str, str]:
    """STK:600519 -> (stock, 600519)；AMV -> (series, AMV)。"""
    text = str(series_id or "").strip()
    if not text:
        return "series", "unknown"
    prefix, _, rest = text.partition(":")
    if prefix and rest:
        kind = KIND_BY_PREFIX.get(f"{prefix}:", prefix.lower())
        return kind, _SAFE.sub("_", rest)
    return "series", _SAFE.sub("_", text)


def _series_id_from(kind: str, code: str) -> str:
    for prefix, name in KIND_BY_PREFIX.items():
        if name == kind:
            return f"{prefix}{code}"
    return code


class KlineArchive:
    """按标的 + 年份组织的 K 线档案库。"""

    def __init__(self, root: Path | str | None = None, revision_window: int | None = None):
        self.root = Path(root) if root is not None else _default_root()
        self.revision_window = int(
            revision_window if revision_window is not None else KLINE_ARCHIVE_REVISION_WINDOW
        )
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # 路径
    # ------------------------------------------------------------------ #
    def series_dir(self, series_id: str) -> Path:
        kind, code = _kind_and_code(series_id)
        return self.root / kind / code

    def year_file(self, series_id: str, year: int | str) -> Path:
        return self.series_dir(series_id) / f"{year}.csv"

    def ensure_dir(self, series_id: str) -> Path:
        path = self.series_dir(series_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    # ------------------------------------------------------------------ #
    # 写入
    # ------------------------------------------------------------------ #
    @staticmethod
    def _normalize_row(row: Sequence) -> dict | None:
        if len(row) >= 6:
            day, open_, high, low, close, volume = row[:6]
            source = str(row[6]) if len(row) > 6 else ""
        elif len(row) == 5:
            day, open_, high, low, close = row[:5]
            volume = 0.0
            source = ""
        else:
            return None
        try:
            day_text = str(day)[:10]
            item = {
                "date": day_text,
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
                "volume": float(volume or 0.0),
                "source": source,
            }
        except (TypeError, ValueError):
            return None
        if len(item["date"]) != 10 or item["date"][4] != "-" or item["date"][7] != "-":
            return None
        if min(item["open"], item["high"], item["low"], item["close"]) <= 0:
            return None
        return item

    def write_bars(
        self,
        series_id: str,
        rows: Iterable[Sequence],
        source: str | None = None,
    ) -> dict:
        """写入 K 线：按年份落文件，同日期在改写窗口内才允许刷新。

        返回 {"inserted", "updated", "kept", "years", "rows"}。
        """
        if not KLINE_ARCHIVE_ENABLED:
            return {"inserted": 0, "updated": 0, "kept": 0, "years": [], "rows": 0}
        items: list[dict] = []
        for row in rows:
            item = self._normalize_row(row)
            if item is None:
                continue
            if source:
                item["source"] = source
            items.append(item)
        if not items:
            return {"inserted": 0, "updated": 0, "kept": 0, "years": [], "rows": 0}

        by_year: dict[str, dict[str, dict]] = {}
        for item in items:
            year = item["date"][:4]
            by_year.setdefault(year, {})[item["date"]] = item

        inserted = 0
        updated = 0
        kept = 0
        total_rows = 0
        years: list[str] = []
        with self._lock:
            self.ensure_dir(series_id)
            for year, payload in sorted(by_year.items()):
                path = self.year_file(series_id, year)
                existing = self._read_year(path)
                window_start = self._window_start(existing)
                merged = dict(existing)
                for day, item in payload.items():
                    if day not in existing:
                        merged[day] = item
                        inserted += 1
                        continue
                    if window_start is None or day >= window_start:
                        merged[day] = item
                        updated += 1
                    else:
                        kept += 1
                self._write_year(path, merged)
                total_rows += len(merged)
                years.append(year)
        return {
            "inserted": inserted,
            "updated": updated,
            "kept": kept,
            "years": years,
            "rows": total_rows,
        }

    def _window_start(self, existing: dict[str, dict]) -> str | None:
        if not existing:
            return None
        days = sorted(existing)
        # 改写窗口 = 最近 N 根；更早的历史保持首次落库的数值
        index = max(0, len(days) - int(self.revision_window))
        return days[index]

    @staticmethod
    def _read_year(path: Path) -> dict[str, dict]:
        if not path.exists():
            return {}
        result: dict[str, dict] = {}
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                day = str(row.get("date") or "")[:10]
                if not day:
                    continue
                try:
                    result[day] = {
                        "date": day,
                        "open": float(row.get("open") or 0),
                        "high": float(row.get("high") or 0),
                        "low": float(row.get("low") or 0),
                        "close": float(row.get("close") or 0),
                        "volume": float(row.get("volume") or 0),
                        "source": str(row.get("source") or ""),
                    }
                except (TypeError, ValueError):
                    continue
        return result

    @staticmethod
    def _write_year(path: Path, rows: dict[str, dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".csv.tmp")
        with temp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADER)
            for day in sorted(rows):
                item = rows[day]
                writer.writerow(
                    [
                        item["date"],
                        f"{item['open']:.4f}",
                        f"{item['high']:.4f}",
                        f"{item['low']:.4f}",
                        f"{item['close']:.4f}",
                        f"{item['volume']:.2f}",
                        item.get("source") or "",
                    ]
                )
        os.replace(temp, path)

    # ------------------------------------------------------------------ #
    # 读取
    # ------------------------------------------------------------------ #
    def read_bars(
        self, series_id: str, start: str | None = None, end: str | None = None
    ) -> list[dict]:
        """读取归档 K 线（跨年份拼接，按日期升序）。"""
        directory = self.series_dir(series_id)
        if not directory.exists():
            return []
        rows: list[dict] = []
        for path in sorted(directory.glob("*.csv")):
            for item in self._read_year(path).values():
                day = item["date"]
                if start and day < start:
                    continue
                if end and day > end:
                    continue
                rows.append(item)
        rows.sort(key=lambda item: item["date"])
        return rows

    def coverage(self, series_id: str) -> dict:
        """覆盖度：总根数、首尾日期、按年分布、占用字节。"""
        directory = self.series_dir(series_id)
        years: dict[str, dict] = {}
        total = 0
        size = 0
        if directory.exists():
            for path in sorted(directory.glob("*.csv")):
                items = self._read_year(path)
                if not items:
                    continue
                days = sorted(items)
                years[path.stem] = {
                    "year": path.stem,
                    "rows": len(items),
                    "firstDate": days[0],
                    "lastDate": days[-1],
                    "firstClose": items[days[0]]["close"],
                    "lastClose": items[days[-1]]["close"],
                }
                total += len(items)
                size += path.stat().st_size
        all_days = [info["firstDate"] for info in years.values()]
        all_last = [info["lastDate"] for info in years.values()]
        return {
            "seriesId": series_id,
            "kind": _kind_and_code(series_id)[0],
            "code": _kind_and_code(series_id)[1],
            "rows": total,
            "firstDate": min(all_days) if all_days else None,
            "lastDate": max(all_last) if all_last else None,
            "years": years,
            "yearCount": len(years),
            "bytes": size,
        }

    def series(self) -> list[dict]:
        """归档里的全部序列（按类型 + 代码排序）。"""
        if not self.root.exists():
            return []
        items: list[dict] = []
        for kind_dir in sorted(self.root.iterdir()):
            if not kind_dir.is_dir():
                continue
            for code_dir in sorted(kind_dir.iterdir()):
                if not code_dir.is_dir():
                    continue
                series_id = _series_id_from(kind_dir.name, code_dir.name)
                coverage = self.coverage(series_id)
                if not coverage["rows"]:
                    continue
                items.append(coverage)
        items.sort(key=lambda item: (item["kind"], item["code"]))
        return items

    def status(self) -> dict:
        """归档库整体状态：目录、文件数、根数、占用空间。"""
        series = self.series()
        files = 0
        for kind_dir in self.root.iterdir() if self.root.exists() else []:
            if not kind_dir.is_dir():
                continue
            for code_dir in kind_dir.iterdir():
                if code_dir.is_dir():
                    files += len(list(code_dir.glob("*.csv")))
        return {
            "enabled": bool(KLINE_ARCHIVE_ENABLED),
            "root": str(self.root),
            "revisionWindow": self.revision_window,
            "seriesCount": len(series),
            "fileCount": files,
            "rows": sum(item["rows"] for item in series),
            "bytes": sum(item["bytes"] for item in series),
            "firstDate": min(
                [item["firstDate"] for item in series if item["firstDate"]] or [None]
            ),
            "lastDate": max([item["lastDate"] for item in series if item["lastDate"]] or [None]),
        }

    # ------------------------------------------------------------------ #
    # 统计
    # ------------------------------------------------------------------ #
    def stats(self, series_id: str, year: str | None = None) -> dict:
        """按年 / 整体统计：涨跌、振幅、胜率、最大回撤、波动率。"""
        rows = self.read_bars(series_id)
        if year:
            rows = [row for row in rows if row["date"].startswith(str(year))]
        if not rows:
            return {"seriesId": series_id, "year": year, "rows": 0, "years": []}
        by_year: dict[str, list[dict]] = {}
        for row in rows:
            by_year.setdefault(row["date"][:4], []).append(row)
        years = [
            self._period_stats(year_key, items) for year_key, items in sorted(by_year.items())
        ]
        return {
            "seriesId": series_id,
            "year": year,
            "rows": len(rows),
            "firstDate": rows[0]["date"],
            "lastDate": rows[-1]["date"],
            "overall": self._period_stats(None, rows),
            "years": years,
        }

    @staticmethod
    def _period_stats(year: str | None, rows: list[dict]) -> dict:
        if not rows:
            return {"year": year, "rows": 0}
        first = rows[0]
        last = rows[-1]
        returns: list[float] = []
        amplitudes: list[float] = []
        up = 0
        peak = float(first["close"])
        max_drawdown = 0.0
        volume = 0.0
        weighted = 0.0
        for index, row in enumerate(rows):
            volume += float(row.get("volume") or 0.0)
            weighted += float(row["close"]) * float(row.get("volume") or 0.0)
            close = float(row["close"])
            if index > 0:
                previous = float(rows[index - 1]["close"])
                if previous > 0:
                    change = close / previous - 1.0
                    returns.append(change)
                    if change > 0:
                        up += 1
                    high = float(row["high"])
                    low = float(row["low"])
                    amplitudes.append((high - low) / previous * 100.0)
            peak = max(peak, close)
            if peak > 0:
                max_drawdown = min(max_drawdown, close / peak - 1.0)
        mean = sum(returns) / len(returns) if returns else 0.0
        variance = (
            sum((value - mean) ** 2 for value in returns) / len(returns) if returns else 0.0
        )
        volatility = math.sqrt(variance) * math.sqrt(244) * 100.0
        return {
            "year": year or "全部",
            "rows": len(rows),
            "firstDate": first["date"],
            "lastDate": last["date"],
            "firstClose": round(float(first["close"]), 3),
            "lastClose": round(float(last["close"]), 3),
            "changePct": round((float(last["close"]) / float(first["close"]) - 1.0) * 100.0, 2)
            if first["close"]
            else None,
            "upRatio": round(up / len(returns) * 100.0, 2) if returns else None,
            "avgAmplitudePct": round(sum(amplitudes) / len(amplitudes), 2) if amplitudes else None,
            "maxDrawdownPct": round(max_drawdown * 100.0, 2),
            "annualVolatilityPct": round(volatility, 2),
            "volumeSum": round(volume, 2),
            "avgPrice": round(weighted / volume, 3) if volume else None,
        }

    # ------------------------------------------------------------------ #
    # 指纹与导出
    # ------------------------------------------------------------------ #
    def fingerprint(self, series_ids: Iterable[str]) -> dict:
        """归档数据的指纹：行数 / 覆盖区间 / 校验和（回测可复现）。"""
        digest = hashlib.sha256()
        rows = 0
        first_date: str | None = None
        last_date: str | None = None
        for series_id in sorted({str(item) for item in series_ids}):
            for row in self.read_bars(series_id):
                rows += 1
                day = str(row["date"])
                if first_date is None or day < first_date:
                    first_date = day
                if last_date is None or day > last_date:
                    last_date = day
                digest.update(
                    "|".join(
                        [
                            series_id,
                            day,
                            f"{float(row['open']):.4f}",
                            f"{float(row['high']):.4f}",
                            f"{float(row['low']):.4f}",
                            f"{float(row['close']):.4f}",
                            f"{float(row.get('volume') or 0):.0f}",
                        ]
                    ).encode("utf-8")
                )
                digest.update(b"\n")
        return {
            "series": len(set(series_ids)),
            "rows": rows,
            "firstDate": first_date,
            "lastDate": last_date,
            "checksum": digest.hexdigest()[:16],
        }

    def export_csv(self, series_id: str) -> str:
        """导出整个序列的 K 线为 CSV 文本。"""
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(HEADER)
        for row in self.read_bars(series_id):
            writer.writerow(
                [
                    row["date"],
                    f"{row['open']:.4f}",
                    f"{row['high']:.4f}",
                    f"{row['low']:.4f}",
                    f"{row['close']:.4f}",
                    f"{row['volume']:.2f}",
                    row.get("source") or "",
                ]
            )
        return buffer.getvalue()


archive = KlineArchive()
