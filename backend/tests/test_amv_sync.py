"""0AMV 每日同步测试（不依赖网络）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.data import amv_sync  # noqa: E402
from valuemeasure.db import Database  # noqa: E402

FINAL_NOW = datetime(2026, 11, 18, 16, 30, tzinfo=amv_sync.MARKET_TZ)
INTRADAY_NOW = datetime(2026, 11, 17, 10, 30, tzinfo=amv_sync.MARKET_TZ)


def snapshot_rows() -> list[dict]:
    return [
        {
            "f12": "600000",
            "f2": 10.0,
            "f17": 9.8,
            "f15": 10.2,
            "f16": 9.7,
            "f21": 1_000_000_000.0,
            "f8": 2.0,
            "f5": 0,
        },
        {
            "f12": "000001",
            "f2": 20.0,
            "f17": 19.8,
            "f15": 20.5,
            "f16": 19.5,
            "f21": 2_000_000_000.0,
            "f8": 1.0,
            "f5": 0,
        },
    ]


class AmvSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "amv-sync.db")
        self.db.init()
        self.db.replace_series("AMV", [("2026-11-16", 100.0)], "compass_screenshot")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_sync_appends_candle_and_state(self) -> None:
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-17", snapshot_rows())
        ):
            result = amv_sync.sync_daily(self.db, now=FINAL_NOW)

        self.assertFalse(result["skipped"])
        self.assertEqual(result["date"], "2026-11-17")
        self.assertEqual(result["stocks"], 2)
        self.assertAlmostEqual(result["close"], 100.0, places=2)
        self.assertGreaterEqual(result["high"], max(result["open"], result["close"]))
        self.assertLessEqual(result["low"], min(result["open"], result["close"]))

        candles = self.db.candles("AMV")
        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0]["date"], "2026-11-17")
        self.assertEqual(self.db.latest("AMV")["date"], "2026-11-17")
        self.assertEqual(len(self.db.amv_states()), 2)
        self.assertIsNotNone(self.db.get_meta("amv_sync_scale"))

    def test_sync_is_idempotent(self) -> None:
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-17", snapshot_rows())
        ):
            amv_sync.sync_daily(self.db, now=FINAL_NOW)
            second = amv_sync.sync_daily(self.db, now=FINAL_NOW)

        self.assertTrue(second["skipped"])
        self.assertEqual(len(self.db.candles("AMV")), 1)

    def test_sync_uses_calibrated_scale(self) -> None:
        self.db.set_meta("amv_sync_scale", "2.0")
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-18", snapshot_rows())
        ):
            result = amv_sync.sync_daily(self.db, now=FINAL_NOW)
        self.assertFalse(result["skipped"])
        self.assertAlmostEqual(result["close"], result["rawClose"] * 2.0, places=2)

    def test_intraday_sync_does_not_lock_trade_date(self) -> None:
        """盘中同步不落库，避免把盘中快照固化成一整天的 0AMV。"""
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-17", snapshot_rows())
        ):
            result = amv_sync.sync_daily(self.db, now=INTRADAY_NOW)

        self.assertTrue(result["skipped"])
        self.assertEqual(result["reason"], "market open")
        self.assertEqual(self.db.candles("AMV"), [])
        self.assertEqual(self.db.amv_states(), {})
        self.assertIsNone(self.db.get_meta("amv_final_date"))

    def test_sync_uses_previous_day_state_history(self) -> None:
        self.db.replace_amv_state_history(
            "2026-11-16",
            [
                ("600000", "2026-11-16", 0.5, 1_000_000_000.0, 9.8),
                ("000001", "2026-11-16", 0.2, 2_000_000_000.0, 19.8),
            ],
        )
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-17", snapshot_rows())
        ):
            result = amv_sync.sync_daily(self.db, now=FINAL_NOW)

        self.assertFalse(result["skipped"])
        states = self.db.amv_states()
        self.assertAlmostEqual(
            states["600000"]["active"],
            0.02 + amv_sync.LAMBDA * 0.98 * 0.5,
            places=6,
        )
        self.assertEqual(self.db.amv_state_latest_date(), "2026-11-17")

    def test_sync_uses_volume_based_turnover(self) -> None:
        """换手率用成交量/流通股本，而不是行情给出的换手率字段。"""
        rows = [
            {
                "f12": "600000",
                "f2": 10.0,
                "f17": 9.8,
                "f15": 10.2,
                "f16": 9.7,
                "f21": 1_000_000_000.0,
                "f8": 1.0,
                "f5": 500_000,
            }
        ]
        with patch.object(
            amv_sync, "fetch_snapshot", return_value=("2026-11-17", rows)
        ):
            amv_sync.sync_daily(self.db, now=FINAL_NOW)
        active = self.db.amv_states()["600000"]["active"]
        self.assertGreater(active, 0.9)


if __name__ == "__main__":
    unittest.main()
