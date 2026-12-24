"""REST API 集成测试（不依赖网络，使用临时数据库 + 演示种子）。"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.api.routes import AppContext, create_router  # noqa: E402
from valuemeasure.data import amv, seed, stocks  # noqa: E402
from valuemeasure.data.sync import SyncService  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.utils.errors import NotFoundError, ValidationError  # noqa: E402
from valuemeasure.web import Request  # noqa: E402


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Database(Path(cls.tmp.name) / "valuemeasure-test.db")
        cls.db.init()
        for series_id, points in seed.generate_all(start="2025-01-01").items():
            cls.db.upsert_many(series_id, points, "seed")
        cls.db.replace_series("AMV", amv.load_points(), "compass_screenshot")
        cls.db.replace_series("AMV_MODEL", amv.load_model_points(), "eastmoney_all_a")
        cls.db.replace_candles("AMV", amv.load_ohlc("screenshot"), "compass_screenshot")
        if amv.OHLC_MODEL_PATH.exists():
            cls.db.replace_candles("AMV_MODEL", amv.load_ohlc("model"), "eastmoney_all_a")
        cls.sync = SyncService(cls.db)
        cls.router = create_router(
            AppContext(
                db=cls.db,
                sync=cls.sync,
                started_at=time.monotonic(),
                started_iso="2026-01-01T00:00:00",
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def call(self, method: str, path: str, body: dict | None = None, query: dict | None = None):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        request = Request(method, path, query or {}, raw, {})
        return self.router.dispatch(method, path, request)

    def test_health(self) -> None:
        result = self.call("GET", "/api/health")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["version"], "1.0.0")

    def test_snapshot_contract(self) -> None:
        result = self.call("GET", "/api/market/snapshot")
        for key in ("asOf", "dataMode", "rates", "zone", "mwi", "regime", "curve", "ladder", "advisory"):
            self.assertIn(key, result)
        self.assertIn(result["zone"]["level"], (1, 2, 3, 4))
        self.assertGreater(result["rates"]["DGS10"]["value"], 0)
        self.assertGreaterEqual(result["mwi"]["value"], 0)
        self.assertLessEqual(result["mwi"]["value"], 100)
        self.assertEqual(len(result["curve"]), 33)
        self.assertEqual(len(result["ladder"]), 9)
        self.assertEqual(len(result["zones"]), 4)
        self.assertIn(result["advisory"]["stance"], {"宏观防御", "谨慎防御", "偏防御", "均衡", "进攻"})
        self.assertEqual(result["regime"]["severity"] in (1, 2, 3, 4), True)
        self.assertIsNotNone(result["amv"])
        self.assertEqual(result["amv"]["count"], 211)
        self.assertEqual(result["amv"]["source"], "compass_screenshot")
        self.assertIn(result["amv"]["signal"]["label"], {"资金流入", "资金流出", "趋势纠缠"})
        self.assertIsNotNone(result["amvModel"])
        self.assertEqual(result["amvModel"]["source"], "eastmoney_all_a")
        self.assertGreater(result["amvModel"]["train"]["r2"], 0.9)
        self.assertEqual(result["amvModel"]["validation"]["commonDays"], 211)

    def test_amv_kline_and_sources(self) -> None:
        sources = self.call("GET", "/api/amv/sources")
        compass = next(item for item in sources["sources"] if item["id"] == "compass")
        self.assertEqual(compass["count"], 211)
        self.assertEqual(compass["first"], "2025-12-30")

        result = self.call("GET", "/api/amv/kline", query={"source": ["compass"], "limit": ["5"]})
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["source"], "compass")
        self.assertEqual(len(result["items"]), 5)
        for item in result["items"]:
            self.assertGreater(item["high"], 0)
            self.assertGreaterEqual(item["high"], max(item["open"], item["close"]))
            self.assertLessEqual(item["low"], min(item["open"], item["close"]))
        self.assertIsNotNone(result["items"][-1]["changePct"])
        self.assertIsNotNone(result["items"][-1]["intradayPct"])

        latest = self.call("GET", "/api/amv/latest", query={"source": ["compass"]})
        self.assertEqual(latest["date"], "2026-11-16")
        self.assertEqual(latest["source"], "compass")

    def test_amv_export(self) -> None:
        response = self.call("GET", "/api/amv/export.csv", query={"source": ["compass"]})
        text = response.body.decode("utf-8-sig")
        self.assertIn("date,open,high,low,close,change,change_pct,intraday_pct,amplitude_pct", text)
        self.assertEqual(len(text.strip().splitlines()), 212)

    def test_series_and_history(self) -> None:
        series = self.call("GET", "/api/rates/series")
        self.assertGreaterEqual(len(series["series"]), 7)

        history = self.call(
            "GET",
            "/api/rates/history",
            query={"days": ["365"], "series": ["DGS10,DGS30"]},
        )
        self.assertGreater(len(history["dates"]), 100)
        self.assertEqual(len(history["series"]), 2)
        self.assertEqual(len(history["series"][0]["values"]), len(history["dates"]))
        self.assertIsNotNone(history["series"][0]["values"][-1])

    def test_export_csv(self) -> None:
        response = self.call(
            "GET",
            "/api/rates/export",
            query={"days": ["90"], "series": ["DGS10,DGS30"]},
        )
        text = response.body.decode("utf-8-sig")
        self.assertIn("date,10Y,30Y", text.splitlines()[0])
        self.assertGreater(len(text.splitlines()), 10)
        self.assertIn("text/csv", response.content_type)

    def test_defaults(self) -> None:
        result = self.call("GET", "/api/valuation/defaults")
        self.assertEqual(len(result["presets"]), 4)
        self.assertGreater(result["marketRate"], 0)
        self.assertIn("assumptions", result)

    def test_evaluate(self) -> None:
        result = self.call(
            "POST",
            "/api/valuation/evaluate",
            body={
                "cashFlow": 100,
                "horizon": 10,
                "nearTermGrowth": 0.15,
                "highGrowthYears": 5,
                "terminalGrowth": 0.03,
                "riskPremium": 0.035,
                "baseRate": 0.045,
                "targetRate": 0.035,
                "pathShape": "linear",
                "compareTargetRate": 0.025,
                "shockBp": 25,
            },
        )
        summary = result["summary"]
        self.assertGreater(summary["value"], 0)
        self.assertGreater(summary["multiple"], 0)
        self.assertLess(summary["impact25UpPct"], 0)
        self.assertEqual(len(result["timeline"]), 10)
        self.assertEqual(len(result["heatmap"]["rates"]), 33)
        self.assertGreater(result["comparison"]["value"], summary["value"])
        self.assertIn("market", result)
        self.assertIn("zone", result["market"])

    def test_evaluate_rejects_invalid_terminal_growth(self) -> None:
        with self.assertRaises(ValidationError):
            self.call(
                "POST",
                "/api/valuation/evaluate",
                body={
                    "terminalGrowth": 0.09,
                    "baseRate": 0.03,
                    "targetRate": 0.03,
                    "riskPremium": 0.0,
                    "pathShape": "static",
                },
            )

    def test_evaluate_with_custom_cash_flows(self) -> None:
        result = self.call(
            "POST",
            "/api/valuation/evaluate",
            body={
                "cashFlow": 100,
                "cashFlows": [110, 121, 133.1],
                "terminalGrowth": 0.02,
                "riskPremium": 0.03,
                "baseRate": 0.045,
                "targetRate": 0.04,
                "pathShape": "linear",
                "compareTargetRate": 0.03,
                "shockBp": 25,
            },
        )
        self.assertEqual(result["assumptions"]["cashFlowMode"], "custom")
        self.assertEqual(result["assumptions"]["horizon"], 3)
        self.assertEqual(len(result["timeline"]), 3)
        self.assertAlmostEqual(result["timeline"][0]["growth"], 0.10, places=6)
        self.assertEqual(len(result["heatmap"]["rates"]), 33)

    def test_invalid_path_shape(self) -> None:
        with self.assertRaises(ValidationError):
            self.call("POST", "/api/valuation/evaluate", body={"pathShape": "unknown"})

    def test_unknown_route(self) -> None:
        with self.assertRaises(NotFoundError):
            self.call("GET", "/api/does-not-exist")

    def test_sync_rejects_unknown_series(self) -> None:
        with self.assertRaises(ValidationError):
            self.sync.run(["NOT_A_SERIES"], trigger="test")

    def test_theory(self) -> None:
        result = self.call("GET", "/api/theory")
        self.assertEqual(len(result["zones"]), 4)
        self.assertEqual(len(result["waterLevels"]), 4)
        self.assertGreater(result["currentRate"], 0)
        self.assertLess(result["currentImpactPct"], 0)
        self.assertTrue(result["formulas"])

    def test_stock_financials(self) -> None:
        demo = stocks.demo_company("600519")
        with patch("valuemeasure.data.stocks.fetch_company", return_value=demo):
            result = self.call("GET", "/api/stocks/financials", query={"code": ["600519"]})
        self.assertEqual(result["code"], "600519")
        self.assertIn("baseRate", result["suggested"])
        self.assertGreater(result["marketRate"], 0)
        self.assertEqual(result["source"], "demo")

    def test_stock_search(self) -> None:
        with patch(
            "valuemeasure.data.stocks.search_stocks",
            return_value=[{"code": "600519", "name": "贵州茅台", "exchange": "SH", "market": "沪市A股"}],
        ):
            result = self.call("GET", "/api/stocks/search", query={"q": ["茅台"]})
        self.assertEqual(result["results"][0]["code"], "600519")

    def test_stock_financials_requires_code(self) -> None:
        with self.assertRaises(ValidationError):
            self.call("GET", "/api/stocks/financials")


if __name__ == "__main__":
    unittest.main()
