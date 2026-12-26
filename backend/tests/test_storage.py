# -*- coding: utf-8 -*-
"""存储层回归测试：增量合并、异常隔离、失败退避、数据指纹与回测留档。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.db import Database  # noqa: E402


SERIES = "STK:600977"


def _bump(row: tuple, delta: float) -> tuple:
    """整根 K 线同幅偏移：保持高低价区间自洽。"""
    day, open_, high, low, close, volume = row
    return (day, open_ + delta, high + delta, low + delta, close + delta, volume)


def _bars(count: int, start: int = 1) -> list[tuple]:
    return [
        (
            f"2026-01-{index:02d}",
            10.0 + index * 0.1,
            10.5 + index * 0.1,
            9.5 + index * 0.1,
            10.2 + index * 0.1,
            1000.0 + index,
        )
        for index in range(start, start + count)
    ]


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "storage.db")
        self.db.init()

    def test_merge_inserts_then_updates(self) -> None:
        first = self.db.merge_candles(SERIES, _bars(10), "eastmoney")
        self.assertEqual(first["inserted"], 10)
        self.assertEqual(first["rows"], 10)

        second = self.db.merge_candles(SERIES, _bars(3, start=8), "eastmoney")
        self.assertEqual(second["updated"], 3)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(len(self.db.candles(SERIES)), 10)

    def test_partial_fetch_does_not_erase_history(self) -> None:
        """残缺抓取不能抹掉已落库的历史 —— 这是替换式写入最大的坑。"""
        self.db.merge_candles(SERIES, _bars(30), "eastmoney")
        self.db.merge_candles(SERIES, _bars(2, start=29), "eastmoney")
        self.assertEqual(len(self.db.candles(SERIES)), 30)
        self.assertEqual(self.db.candles(SERIES)[0]["date"], "2026-01-01")

    def test_deep_history_is_not_rewritten(self) -> None:
        """超出改写窗口的旧值保留原样，保证回测结果可复现。"""
        self.db.merge_candles(SERIES, _bars(30), "eastmoney")
        original = self.db.candles(SERIES)[0]["close"]
        revised = list(_bars(30))
        revised[0] = _bump(revised[0], 5.0)
        result = self.db.merge_candles(SERIES, revised, "eastmoney", revision_window=5)
        self.assertEqual(result["kept"], 25)
        self.assertEqual(result["quarantined"], 0)
        self.assertEqual(self.db.candles(SERIES)[0]["close"], original)

    def test_invalid_bars_go_to_quarantine(self) -> None:
        bad = [
            ("2026-02-01", 0.0, 0.0, 0.0, 0.0, 100.0),
            ("2026-02-02", 12.0, 11.0, 13.0, 12.5, 100.0),
        ]
        result = self.db.merge_candles(SERIES, bad, "eastmoney")
        self.assertEqual(result["quarantined"], 2)
        self.assertEqual(result["rows"], 0)
        rows = self.db.recent_quarantine(10)
        self.assertEqual(len(rows), 2)
        reasons = {row["reason"] for row in rows}
        self.assertIn("价格非正", reasons)
        self.assertIn("高低价区间不自洽", reasons)

    def test_failure_records_backoff_and_success_clears_it(self) -> None:
        self.db.merge_candles(SERIES, _bars(5), "eastmoney")
        self.db.note_series_failure(SERIES, "Remote end closed connection without response")
        state = self.db.series_state(SERIES)
        self.assertEqual(state["fail_count"], 1)
        self.assertEqual(state["status"], "error")
        self.assertTrue(state["next_retry_at"])
        self.assertTrue(self.db.series_in_backoff(SERIES))

        self.db.note_series_success(SERIES, "eastmoney", note="ok")
        state = self.db.series_state(SERIES)
        self.assertEqual(state["fail_count"], 0)
        self.assertIsNone(state["last_error"])
        self.assertIsNone(state["next_retry_at"])
        self.assertEqual(state["rows"], 5)
        self.assertFalse(self.db.series_in_backoff(SERIES))

    def test_failure_keeps_local_coverage_visible(self) -> None:
        """抓取失败时，状态里仍要显示本地保留了多少历史，不能显示为空。"""
        self.db.merge_candles(SERIES, _bars(12), "eastmoney")
        self.db.note_series_failure(SERIES, "Remote end closed connection without response")
        state = self.db.series_state(SERIES)
        self.assertEqual(state["rows"], 12)
        self.assertEqual(state["first_date"], "2026-01-01")
        self.assertEqual(state["last_date"], "2026-01-12")

    def test_fingerprint_is_stable_and_sensitive(self) -> None:
        self.db.merge_candles(SERIES, _bars(10), "eastmoney")
        first = self.db.data_fingerprint([SERIES])
        second = self.db.data_fingerprint([SERIES])
        self.assertEqual(first, second)
        self.assertEqual(first["rows"], 10)
        self.assertEqual(first["firstDate"], "2026-01-01")

        changed = list(_bars(10))
        changed[-1] = _bump(changed[-1], 1.0)
        self.db.merge_candles(SERIES, changed, "eastmoney")
        self.assertNotEqual(self.db.data_fingerprint([SERIES])["checksum"], first["checksum"])

    def test_backtest_run_is_archived(self) -> None:
        self.db.merge_candles(SERIES, _bars(10), "eastmoney")
        fingerprint = self.db.data_fingerprint([SERIES])
        run_id = self.db.record_backtest_run({"positionPct": 20}, {"totalReturn": 7.09}, fingerprint)
        self.assertGreater(run_id, 0)
        runs = self.db.recent_backtest_runs(5)
        self.assertEqual(runs[0]["id"], run_id)
        self.assertEqual(runs[0]["params"]["positionPct"], 20)
        self.assertEqual(runs[0]["snapshot"]["checksum"], fingerprint["checksum"])

    def test_old_database_gets_fail_count_column(self) -> None:
        """旧库升级：series_state 需要补 fail_count 列。"""
        legacy = Path(self.tmp) / "legacy.db"
        conn = __import__("sqlite3").connect(legacy)
        conn.execute(
            "CREATE TABLE series_state (series_id TEXT PRIMARY KEY, source TEXT, rows INTEGER "
            "NOT NULL DEFAULT 0, first_date TEXT, last_date TEXT, last_success_at TEXT, "
            "last_attempt_at TEXT, last_error TEXT, next_retry_at TEXT, status TEXT NOT NULL "
            "DEFAULT 'unknown', note TEXT, updated_at TEXT NOT NULL)"
        )
        conn.commit()
        conn.close()
        database = Database(legacy)
        database.init()
        columns = {
            row["name"]
            for row in database.connect().execute("PRAGMA table_info(series_state)").fetchall()
        }
        self.assertIn("fail_count", columns)


if __name__ == "__main__":
    unittest.main()
