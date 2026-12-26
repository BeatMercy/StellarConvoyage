# -*- coding: utf-8 -*-
"""分时落库与多源抓取回归测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.db import Database  # noqa: E402
from valuemeasure.data import intraday  # noqa: E402


def _session(day: str, bars: int = 240, close: float = 10.0) -> dict:
    minutes = []
    for index in range(bars):
        minutes.append(f"{9 + (index + 30) // 60:02d}:{(index + 30) % 60:02d}")
    return {
        "date": day,
        "preClose": close - 1,
        "preCloseExact": True,
        "bars": [
            {
                "time": minute,
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "volume": 1000.0,
                "amount": close * 1000.0,
                "avg": close,
            }
            for minute in minutes
        ],
    }


class IntradayStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "intra.db")
        self.db.init()

    def test_upsert_and_read_back(self) -> None:
        session = _session("2026-12-25")
        written = self.db.upsert_intraday_bars(
            "STK:600977", session["date"], session["bars"], "eastmoney", session["preClose"]
        )
        self.assertEqual(written, 240)
        dates = self.db.intraday_dates("STK:600977")
        self.assertEqual(dates, ["2026-12-25"])
        stored = self.db.intraday_session("STK:600977", "2026-12-25")
        self.assertIsNotNone(stored)
        self.assertEqual(len(stored["bars"]), 240)
        self.assertEqual(stored["preClose"], 9.0)
        self.assertEqual(stored["source"], "eastmoney")

    def test_upsert_is_idempotent(self) -> None:
        session = _session("2026-12-25")
        self.db.upsert_intraday_bars("STK:600977", session["date"], session["bars"], "a", 9.0)
        self.db.upsert_intraday_bars("STK:600977", session["date"], session["bars"], "b", 9.5)
        stored = self.db.intraday_session("STK:600977", "2026-12-25")
        self.assertEqual(len(stored["bars"]), 240)
        self.assertEqual(stored["source"], "b")

    def test_multiple_days_accumulate(self) -> None:
        for index, day in enumerate(("2026-12-23", "2026-12-24", "2026-12-25")):
            session = _session(day, bars=10)
            self.db.upsert_intraday_bars("STK:600977", day, session["bars"], "sina", 9.0)
        dates = self.db.intraday_dates("STK:600977")
        self.assertEqual(dates, ["2026-12-25", "2026-12-24", "2026-12-23"])

    def test_local_coverage(self) -> None:
        for code in ("STK:600977", "STK:688126"):
            session = _session("2026-12-25", bars=5)
            self.db.upsert_intraday_bars(code, session["date"], session["bars"], "sina", 9.0)
        coverage = self.db.intraday_local_coverage()
        self.assertEqual(set(coverage), {"STK:600977", "STK:688126"})
        self.assertEqual(coverage["STK:600977"], ["2026-12-25"])

    def test_missing_session_returns_none(self) -> None:
        self.assertIsNone(self.db.intraday_session("STK:600977", "2020-01-01"))


class IntradayMergeTests(unittest.TestCase):
    """在线数据与本地历史合并。"""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "merge.db")
        self.db.init()
        self.info = {
            "code": "600977",
            "market": "SH",
            "currency": "CNY",
            "board": "沪市A股",
            "secid": "1.600977",
        }

    def test_merge_writes_online_data_into_local(self) -> None:
        payload = {"source": "sina", "sessions": [_session("2026-12-25", bars=30)]}
        merged = intraday._merge_local(payload, self.db, self.info)
        self.assertEqual(merged["dates"], ["2026-12-25"])
        self.assertEqual(self.db.intraday_dates("STK:600977"), ["2026-12-25"])

    def test_merge_keeps_older_local_days(self) -> None:
        """本地已有的更早交易日不会被在线数据覆盖掉。"""
        old = _session("2026-12-01", bars=20)
        self.db.upsert_intraday_bars("STK:600977", old["date"], old["bars"], "sina", 9.0)
        payload = {"source": "sina", "sessions": [_session("2026-12-25", bars=30)]}
        merged = intraday._merge_local(payload, self.db, self.info)
        self.assertIn("2026-12-01", merged["dates"])
        self.assertIn("2026-12-25", merged["dates"])
        # 最新在前
        self.assertEqual(merged["dates"][0], "2026-12-25")

    def test_merge_without_db_returns_payload(self) -> None:
        payload = {"source": "sina", "sessions": []}
        merged = intraday._merge_local(payload, None, self.info)
        self.assertEqual(merged, payload)

    def test_local_payload_requires_db(self) -> None:
        self.assertIsNone(intraday._local_payload(self.info, None))


if __name__ == "__main__":
    unittest.main()
