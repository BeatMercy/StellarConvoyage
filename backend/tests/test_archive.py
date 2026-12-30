# -*- coding: utf-8 -*-
"""K 线长期归档回归测试：按年份落盘、增量合并、改写保护、统计与双写。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.db import Database  # noqa: E402
from valuemeasure.store.kline_archive import KlineArchive  # noqa: E402


SERIES = "STK:600519"


def _bars(count: int, start_year: int = 2024, price: float = 100.0) -> list[tuple]:
    """合成日线：日期严格递增、跳过周末，因此能跨年份。"""
    rows: list[tuple] = []
    cursor = date(start_year, 1, 1)
    for index in range(count):
        while cursor.weekday() >= 5:
            cursor += timedelta(days=1)
        rows.append(
            (
                cursor.isoformat(),
                price + index,
                price + index + 1,
                price + index - 1,
                price + index + 0.5,
                1000.0 + index,
            )
        )
        cursor += timedelta(days=1)
    return rows


class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.archive = KlineArchive(root=Path(self.tmp) / "klines")

    def test_write_creates_year_files(self) -> None:
        """按年份分文件落盘，目录结构是 <kind>/<code>/<year>.csv。"""
        result = self.archive.write_bars(SERIES, _bars(40), "eastmoney")
        self.assertEqual(result["inserted"], 40)
        directory = self.archive.series_dir(SERIES)
        self.assertTrue(directory.exists())
        self.assertTrue((directory / "2024.csv").exists())
        rows = self.archive.read_bars(SERIES)
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows[0]["date"], "2024-01-01")
        self.assertEqual(rows[-1]["source"], "eastmoney")

    def test_append_never_truncates(self) -> None:
        """新的一年自动新建文件，历史年份不会被删。"""
        self.archive.write_bars(SERIES, _bars(5, 2024), "eastmoney")
        self.archive.write_bars(SERIES, _bars(5, 2025), "eastmoney")
        coverage = self.archive.coverage(SERIES)
        self.assertEqual(coverage["rows"], 10)
        self.assertEqual(coverage["yearCount"], 2)
        self.assertTrue((self.archive.series_dir(SERIES) / "2024.csv").exists())
        self.assertTrue((self.archive.series_dir(SERIES) / "2025.csv").exists())

    def test_revision_window_protects_history(self) -> None:
        """窗口外的历史不被改写，窗口内允许刷新。"""
        rows = _bars(140, 2024)
        self.archive.write_bars(SERIES, rows, "eastmoney")
        # 改动最早的一根：应被保留
        old = rows[0]
        revised = (old[0], old[1] + 50, old[2] + 50, old[3] + 50, old[4] + 50, old[5])
        result = self.archive.write_bars(SERIES, [revised], "tencent")
        self.assertEqual(result["kept"], 1)
        self.assertEqual(result["updated"], 0)
        stored = {row["date"]: row for row in self.archive.read_bars(SERIES)}
        self.assertAlmostEqual(stored[old[0]]["close"], float(old[4]), places=3)

    def test_recent_bar_can_be_refreshed(self) -> None:
        """最近一根允许被刷新（复权因子变化要能跟上）。"""
        rows = _bars(10, 2026)
        self.archive.write_bars(SERIES, rows, "eastmoney")
        last = rows[-1]
        revised = (last[0], last[1] + 1, last[2] + 1, last[3] + 1, last[4] + 1, last[5])
        result = self.archive.write_bars(SERIES, [revised], "tencent")
        self.assertEqual(result["updated"], 1)
        stored = {row["date"]: row for row in self.archive.read_bars(SERIES)}
        self.assertAlmostEqual(stored[last[0]]["close"], float(last[4]) + 1, places=3)

    def test_stats_by_year(self) -> None:
        """年度统计：涨跌、上涨占比、最大回撤、波动率。"""
        self.archive.write_bars(SERIES, _bars(30, 2025), "eastmoney")
        payload = self.archive.stats(SERIES)
        self.assertEqual(payload["rows"], 30)
        self.assertEqual(len(payload["years"]), 1)
        year = payload["years"][0]
        self.assertEqual(year["year"], "2025")
        self.assertEqual(year["rows"], 30)
        self.assertIsNotNone(year["changePct"])
        self.assertIsNotNone(year["maxDrawdownPct"])
        self.assertIsNotNone(year["annualVolatilityPct"])

    def test_series_and_status(self) -> None:
        """归档列表与整体状态。"""
        self.archive.write_bars(SERIES, _bars(6, 2026), "eastmoney")
        self.archive.write_bars("AMV", _bars(4, 2026), "eastmoney")
        series = self.archive.series()
        self.assertEqual(len(series), 2)
        kinds = {item["kind"] for item in series}
        self.assertIn("stock", kinds)
        self.assertIn("series", kinds)
        status = self.archive.status()
        self.assertEqual(status["seriesCount"], 2)
        self.assertEqual(status["rows"], 10)


class DualWriteTests(unittest.TestCase):
    """SQLite 热数据与文件档案双写。"""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.archive = KlineArchive(root=Path(self.tmp) / "klines")
        self.db = Database(Path(self.tmp) / "dual.db", archive=self.archive)
        self.db.init()

    def test_merge_writes_archive(self) -> None:
        """merge_candles 落库的同时写进文件档案。"""
        rows = _bars(20, 2026)
        self.db.merge_candles(SERIES, rows, "eastmoney")
        hot = self.db.candles(SERIES)
        cold = self.db.archive_candles(SERIES)
        self.assertEqual(len(hot), 20)
        self.assertEqual(len(cold), 20)
        self.assertEqual(cold[-1]["date"], hot[-1]["date"])
        self.assertEqual(cold[-1]["source"], "eastmoney")

    def test_backfill_existing_rows(self) -> None:
        """已有 candles 可一次性回填进归档。"""
        self.db.merge_candles(SERIES, _bars(12, 2025), "eastmoney")
        self.db.archive_candles(SERIES)
        result = self.db.backfill_archive()
        self.assertEqual(result["series"], 1)
        self.assertEqual(len(self.db.archive_candles(SERIES)), 12)

    def test_backtest_merges_archive_and_hot(self) -> None:
        """回测取数 = 归档历史 + 热数据，同一日期以热数据为准。"""
        self.db.merge_candles(SERIES, _bars(10, 2025), "eastmoney")
        # 归档里多出一段更早的历史
        self.archive.write_bars(SERIES, _bars(5, 2024), "eastmoney")
        merged = self.db.candles_for_backtest(SERIES)
        self.assertEqual(len(merged), 15)
        self.assertEqual(merged[0]["date"][:4], "2024")
        self.assertEqual(merged[-1]["date"][:4], "2025")


if __name__ == "__main__":
    unittest.main()
