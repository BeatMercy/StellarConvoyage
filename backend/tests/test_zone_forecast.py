# -*- coding: utf-8 -*-
"""买入区间锚定的分时做 T 价格预测测试。"""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.api.routes import AppContext, create_router  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.engine import zone_forecast  # noqa: E402
from valuemeasure.web import Request  # noqa: E402


def _timeline(count: int) -> list[str]:
    """A 股交易时钟：09:30-11:30 / 13:00-15:00。"""
    stamps: list[str] = []
    for minute in range(count):
        total = 9 * 60 + 30 + minute if minute < 120 else 13 * 60 + (minute - 120)
        stamps.append(f"{total // 60:02d}:{total % 60:02d}")
    return stamps


def _bars(prices: list[float], avg: float | None = None) -> list[dict]:
    rows = []
    for index, price in enumerate(prices):
        rows.append(
            {
                "time": _timeline(len(prices))[index],
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 1000.0,
                "amount": price * 1000.0,
                "avg": price if avg is None else avg,
            }
        )
    return rows


PLAN = {"buyLow": 25.0, "buyHigh": 26.0, "addPrice": 24.5, "target1": 26.5, "stop": 23.8}


class ZoneForecastTests(unittest.TestCase):
    def test_requires_buy_zone(self) -> None:
        result = zone_forecast.compute_zone_forecast(_bars([26.0] * 5), {})
        self.assertEqual(result["n"], 0)
        self.assertIn("买入区间", result["reason"])

    def test_requires_bars(self) -> None:
        result = zone_forecast.compute_zone_forecast([], PLAN)
        self.assertEqual(result["n"], 0)
        self.assertIn("分时", result["reason"])

    def test_phase_labels_follow_buy_zone(self) -> None:
        prices = [27.0, 26.5, 25.5, 24.0]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        self.assertEqual(result["series"]["phase"], ["above", "above", "in", "below"])

    def test_swapped_bounds_are_normalized(self) -> None:
        result = zone_forecast.compute_zone_forecast(
            _bars([26.0]), {"buyLow": 26.0, "buyHigh": 25.0}
        )
        self.assertEqual(result["plan"]["buyHigh"], 26.0)
        self.assertEqual(result["plan"]["buyLow"], 25.0)

    def test_single_bound_fills_both_sides(self) -> None:
        result = zone_forecast.compute_zone_forecast(_bars([26.0]), {"buyLow": 25.5})
        self.assertEqual(result["plan"]["buyHigh"], 25.5)
        self.assertEqual(result["plan"]["buyLow"], 25.5)

    def test_farther_level_has_lower_touch_probability(self) -> None:
        prices = [27.0 + 0.01 * (i % 5) for i in range(60)]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        series = result["series"]
        self.assertLess(series["reachLow"][-1], series["reachHigh"][-1])

    def test_touch_probability_is_zero_after_close(self) -> None:
        bars = _bars([27.0] * 240)
        result = zone_forecast.compute_zone_forecast(bars, PLAN)
        self.assertEqual(result["series"]["reachHigh"][-1], 0.0)
        self.assertEqual(result["series"]["reachLow"][-1], 0.0)

    def test_reachable_band_brackets_price(self) -> None:
        prices = [26.4 + 0.02 * (i % 7) for i in range(80)]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        series = result["series"]
        index = -1
        self.assertLessEqual(series["bandLower"][index], series["close"][index])
        self.assertGreaterEqual(series["bandUpper"][index], series["close"][index])

    def test_sell_anchor_respects_target1(self) -> None:
        prices = [27.0 + 0.01 * (i % 5) for i in range(60)]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        series = result["series"]
        for buy, sell in zip(series["tBuy"], series["tSell"]):
            self.assertLessEqual(sell, PLAN["target1"])
            self.assertGreaterEqual(sell, buy)

    def test_net_space_deducts_round_trip_fee(self) -> None:
        prices = [27.0 + 0.01 * (i % 5) for i in range(60)]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        series = result["series"]
        index = -1
        buy = series["tBuy"][index]
        sell = series["tSell"][index]
        gross = (sell - buy) / buy * 10000.0
        self.assertAlmostEqual(series["netBp"][index], gross - 20.0, places=1)

    def test_buy_anchor_follows_phase(self) -> None:
        prices = [27.0, 27.0, 25.5, 24.0]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        series = result["series"]
        # 区间上方：等回落接在区间上沿
        self.assertEqual(series["tBuy"][0], PLAN["buyHigh"])
        # 区间内：就在现价接
        self.assertEqual(series["tBuy"][2], 25.5)
        # 已跌穿：只有加仓深水价才接
        self.assertEqual(series["tBuy"][3], PLAN["addPrice"])

    def test_stop_invalidates_the_zone(self) -> None:
        prices = [27.0, 23.5]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        self.assertFalse(result["series"]["invalid"][0])
        self.assertTrue(result["series"]["invalid"][1])

    def test_first_touch_is_recorded(self) -> None:
        prices = [27.0, 26.5, 25.8, 24.9]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        # 25.8 首次跌进买入区间上沿，24.9 才摸到区间下沿
        self.assertEqual(result["firstTouch"]["buyHigh"], 2)
        self.assertEqual(result["firstTouch"]["buyLow"], 3)
        # 加仓深水价 24.5 还没摸到
        self.assertIsNone(result["firstTouch"]["addPrice"])

    def test_summary_exposes_three_levels(self) -> None:
        prices = [27.0 + 0.01 * (i % 5) for i in range(60)]
        result = zone_forecast.compute_zone_forecast(_bars(prices), PLAN)
        keys = {row["key"] for row in result["summary"]["levels"]}
        self.assertEqual(keys, {"buyHigh", "buyLow", "addPrice"})


class ZoneForecastApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "zone.db")
        self.db.init()
        self.db.upsert_track_item(
            {
                "code": "688126",
                "name": "沪硅产业",
                "market": "SH",
                "buy_low": 25.0,
                "buy_high": 26.0,
                "add_price": 24.5,
                "target1": 26.5,
                "stop_price": 23.8,
            }
        )
        self.router = create_router(
            AppContext(
                db=self.db,
                sync=None,
                started_at=time.monotonic(),
                started_iso="2026-01-01T00:00:00",
            )
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def call(self, method: str, path: str, query: dict | None = None):
        request = Request(method, path, query or {}, b"", {})
        return self.router.dispatch(method, path, request)

    def test_watchlist_carries_the_plan(self) -> None:
        result = self.call("GET", "/api/intraday/watchlist")
        item = next(row for row in result["items"] if row["code"] == "688126")
        self.assertEqual(item["plan"]["buyLow"], 25.0)
        self.assertEqual(item["plan"]["buyHigh"], 26.0)

    def test_forecast_endpoint_returns_anchored_levels(self) -> None:
        payload = {
            "code": "688126",
            "dates": ["2026-12-25"],
            "sessions": [
                {
                    "date": "2026-12-25",
                    "preClose": 25.5,
                    "bars": _bars([27.0 + 0.01 * (i % 5) for i in range(120)]),
                }
            ],
        }
        with patch("valuemeasure.data.intraday.fetch_series", return_value=payload):
            result = self.call(
                "GET",
                "/api/intraday/forecast",
                query={"code": ["688126"], "date": ["2026-12-25"]},
            )
        self.assertEqual(result["date"], "2026-12-25")
        self.assertEqual(result["plan"]["buyHigh"], 26.0)
        forecast = result["forecast"]
        self.assertIsNone(forecast["reason"])
        self.assertEqual(forecast["levels"]["buyLow"], 25.0)
        self.assertEqual(len(forecast["series"]["reachHigh"]), 120)
        self.assertGreater(forecast["summary"]["tSell"], forecast["summary"]["tBuy"])

    def test_forecast_without_plan_explains_why(self) -> None:
        self.db.upsert_track_item({"code": "600519", "name": "贵州茅台", "market": "SH"})
        payload = {
            "code": "600519",
            "dates": ["2026-12-25"],
            "sessions": [
                {
                    "date": "2026-12-25",
                    "preClose": 1500.0,
                    "bars": _bars([1500.0] * 30),
                }
            ],
        }
        with patch("valuemeasure.data.intraday.fetch_series", return_value=payload):
            result = self.call(
                "GET",
                "/api/intraday/forecast",
                query={"code": ["600519"], "date": ["2026-12-25"]},
            )
        self.assertIn("买入区间", result["forecast"]["reason"])


if __name__ == "__main__":
    unittest.main()
