"""24 小时永续合约（暗盘）行情：Hyperliquid HIP-3 抓取与跟踪服务测试（不依赖网络）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.data import perp  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.services import track  # noqa: E402
from valuemeasure.utils.errors import ValidationError  # noqa: E402

MARKETS = [
    {"name": "xyz:ANT", "maxLeverage": 10},
    {"name": "xyz:AAPL", "maxLeverage": 5},
]

CONTEXT = {
    "coin": "xyz:ANT",
    "markPx": 128.18,
    "midPx": 128.14,
    "oraclePx": 128.23,
    "prevDayPx": 127.1,
    "dayNtlVlm": 546567106.72,
    "dayBaseVlm": 4309845.35,
    "openInterest": 4084476.86,
    "funding": -1.65587e-05,
    "premium": -0.0007,
    "maxLeverage": 10,
}

CANDLES = [
    {"t": 1764547200000, "o": 120.0, "h": 131.0, "l": 119.0, "c": 130.0, "v": 1000.0},
    {"t": 1764633600000, "o": 130.0, "h": 132.0, "l": 121.0, "c": 125.0, "v": 2000.0},
]


class PerpDataTests(unittest.TestCase):
    def test_resolve_coin(self) -> None:
        with patch.object(perp, "list_markets", return_value=MARKETS):
            self.assertEqual(perp.resolve_coin("ANT"), "xyz:ANT")
            self.assertEqual(perp.resolve_coin("ant"), "xyz:ANT")
            self.assertIsNone(perp.resolve_coin("TSLA"))

    def test_fetch_daily_parses_candles(self) -> None:
        with patch.object(perp, "_post", return_value=CANDLES):
            rows = perp.fetch_daily("xyz:ANT")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["date"], "2025-12-01")
        self.assertEqual(rows[0]["close"], 130.0)
        self.assertEqual(rows[0]["volume"], 1000.0)

    def test_fetch_context_matches_case(self) -> None:
        payload = [{"universe": MARKETS}, [{"markPx": "128.18", "dayNtlVlm": "546567106.72"}]]
        with patch.object(perp, "_post", return_value=payload):
            context = perp.fetch_context("xyz:ANT")
        self.assertEqual(context["coin"], "xyz:ANT")
        self.assertAlmostEqual(context["markPx"], 128.18)
        self.assertAlmostEqual(context["dayNtlVlm"], 546567106.72)

    def test_sync_all_stores_full_history(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        try:
            db = Database(Path(tmp.name) / "perp-sync.db")
            db.init()
            history = [
                {
                    "date": "2026-10-26",
                    "open": 100.0,
                    "high": 105.0,
                    "low": 99.0,
                    "close": 103.0,
                    "volume": 1000.0,
                },
                {
                    "date": "2026-10-27",
                    "open": 103.0,
                    "high": 108.0,
                    "low": 101.0,
                    "close": 107.0,
                    "volume": 2000.0,
                },
            ]
            with patch.object(perp, "list_markets", return_value=MARKETS), patch.object(
                perp, "fetch_daily", return_value=history
            ):
                outcome = perp.sync_all(db, ["ANT", "TSLA"])
            self.assertEqual(len(outcome["results"]), 2)
            ant = next(item for item in outcome["results"] if item["symbol"] == "ANT")
            self.assertTrue(ant["ok"])
            self.assertEqual(ant["bars"], 2)
            self.assertEqual(ant["coin"], "xyz:ANT")
            # 没有对应合约的标的应标记失败，而不是抛错中断整批
            tsla = next(item for item in outcome["results"] if item["symbol"] == "TSLA")
            self.assertFalse(tsla["ok"])
            self.assertIn("无对应永续合约", tsla["error"])
            stored = db.perp_daily_rows("ANT")
            self.assertEqual([row["date"] for row in stored], ["2026-10-26", "2026-10-27"])
            self.assertEqual(stored[-1]["close"], 107.0)
        finally:
            tmp.cleanup()


class PerpTrackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "perp-test.db")
        self.db.init()
        self.db.upsert_track_item(
            {
                "code": "ANT",
                "name": "Anthropic",
                "market": "US",
                "currency": "USD",
                "board": "美股",
                "status": "watch",
            }
        )
        # 美股日 K：2026-12-14（周一）收盘 123.21；12-15 收盘 128.66
        self.db.replace_candles(
            track.series_id("ANT"),
            [
                ("2026-12-14", 117.55, 131.18, 117.25, 123.21, 153819188.0),
                ("2026-12-15", 125.62, 131.84, 123.31, 128.66, 65487681.0),
            ],
            "test",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _patch_perp(self):
        return (
            patch.object(perp, "resolve_coin", return_value="xyz:ANT"),
            patch.object(
                perp,
                "fetch_daily",
                return_value=[
                    {
                        "date": "2026-12-12",
                        "open": 119.0,
                        "high": 121.0,
                        "low": 118.0,
                        "close": 120.0,
                        "volume": 351390.58,
                    },
                    {
                        "date": "2026-12-13",
                        "open": 120.0,
                        "high": 121.5,
                        "low": 119.0,
                        "close": 120.27,
                        "volume": 270887.98,
                    },
                    {
                        "date": "2026-12-14",
                        "open": 120.25,
                        "high": 131.09,
                        "low": 116.3,
                        "close": 125.16,
                        "volume": 4164842.14,
                    },
                    {
                        "date": "2026-12-15",
                        "open": 125.13,
                        "high": 131.71,
                        "low": 122.58,
                        "close": 128.15,
                        "volume": 2232434.44,
                    },
                ],
            ),
            patch.object(perp, "fetch_context", return_value=CONTEXT),
        )

    def test_perp_payload(self) -> None:
        resolve, fetch, context = self._patch_perp()
        with resolve, fetch, context:
            payload = track.perp_payload(self.db, "ANT")
        self.assertEqual(payload["coin"], "xyz:ANT")
        self.assertEqual(payload["source"], "hyperliquid_hip3")
        self.assertEqual(len(payload["rows"]), 4)
        # 周末两根 K 线
        self.assertEqual(payload["summary"]["weekendBars"], 2)
        # 与美股收盘的偏离：125.16 / 123.21 - 1
        monday = next(row for row in payload["rows"] if row["date"] == "2026-12-14")
        self.assertAlmostEqual(monday["premium"], 1.58, places=2)
        self.assertTrue(monday["weekend"] is False)
        saturday = next(row for row in payload["rows"] if row["date"] == "2026-12-12")
        self.assertTrue(saturday["weekend"] is True)
        self.assertIsNone(saturday["stockClose"])
        # 成交额近似
        self.assertAlmostEqual(saturday["notional"], 351390.58 * 120.0, places=2)
        self.assertAlmostEqual(payload["summary"]["premium"], -0.4, places=2)
        self.assertAlmostEqual(payload["summary"]["openInterestNotional"], 4084476.86 * 128.18, places=2)
        self.assertEqual(self.db.perp_daily_rows("ANT")[-1]["date"], "2026-12-15")

    def test_perp_snapshot_in_track_list(self) -> None:
        resolve, fetch, context = self._patch_perp()
        with resolve, fetch, context:
            track.perp_payload(self.db, "ANT")
        listing = track.list_payload(self.db)
        ant = next(entry for entry in listing["items"] if entry["code"] == "ANT")
        self.assertEqual(ant["perp"]["date"], "2026-12-15")
        self.assertAlmostEqual(ant["perp"]["premium"], -0.4, places=2)

    def test_perp_requires_us_and_listed_item(self) -> None:
        with self.assertRaises(ValidationError):
            track.perp_payload(self.db, "688126")
        self.db.upsert_track_item(
            {
                "code": "AAPL",
                "name": "Apple",
                "market": "US",
                "currency": "USD",
                "board": "美股",
                "status": "watch",
            }
        )
        with patch.object(perp, "resolve_coin", return_value=None):
            with self.assertRaises(ValidationError):
                track.perp_payload(self.db, "AAPL")

    def test_refresh_updates_perp_for_us(self) -> None:
        bars = [
            {
                "date": "2026-12-15",
                "open": 125.62,
                "high": 131.84,
                "low": 123.31,
                "close": 128.66,
                "volume": 65487681.0,
            }
        ]
        resolve, fetch, context = self._patch_perp()
        with patch.object(
            track.klines,
            "fetch_daily",
            return_value={"name": "Anthropic", "bars": bars, "source": "test"},
        ), patch.object(track.darkpool, "fetch_daily", return_value=[]), resolve, fetch, context:
            result = track.refresh(self.db, "ANT")
        entry = result["results"][0]
        self.assertTrue(entry["ok"])
        self.assertIsNotNone(entry["perp"])
        self.assertEqual(entry["perp"]["coin"], "xyz:ANT")
        self.assertEqual(entry["perp"]["bars"], 4)
        self.assertIsNone(entry["perpError"])

    def test_detail_with_perp_source_runs_indicator_engine(self) -> None:
        """暗盘序列要能直接喂给指标引擎，产出 BBI / KDJ / 信号。"""
        resolve, fetch, context = self._patch_perp()
        with resolve, fetch, context:
            track.perp_payload(self.db, "ANT")
        detail = track.detail_with_source(self.db, "ANT", source="perp")
        self.assertEqual(detail["meta"]["series"], "perp")
        self.assertEqual(detail["meta"]["count"], 4)
        # 指标字段必须存在
        self.assertIn("j", detail["latest"])
        self.assertIn("scores", detail["latest"])
        self.assertIn("flags", detail["latest"])
        stock = track.detail(self.db, "ANT")
        self.assertEqual(stock["meta"]["series"], "stock")

    def test_detail_perp_source_requires_us(self) -> None:
        self.db.upsert_track_item(
            {
                "code": "600977",
                "name": "中国电影",
                "market": "SH",
                "currency": "CNY",
                "board": "沪市A股",
                "status": "watch",
            }
        )
        with self.assertRaises(ValidationError):
            track.detail_with_source(self.db, "600977", source="perp")

    def test_perp_signal_snapshot_in_track_list(self) -> None:
        # 指标引擎至少需要 10 根才有 KDJ，因此这里直接铺 14 根
        rows = [
            {
                "date": f"2026-11-{26 + index:02d}" if index < 4 else f"2026-12-{index - 3:02d}",
                "open": 100.0 + index,
                "high": 102.0 + index,
                "low": 98.0 + index,
                "close": 101.0 + index,
                "volume": 1000.0 + index * 10,
            }
            for index in range(14)
        ]
        self.db.replace_perp_daily("ANT", rows, "test")
        listing = track.list_payload(self.db)
        ant = next(entry for entry in listing["items"] if entry["code"] == "ANT")
        self.assertIn("signals", ant["perp"])
        self.assertIn("advice", ant["perp"])
        self.assertIn("latest", ant["perp"])


if __name__ == "__main__":
    unittest.main()
