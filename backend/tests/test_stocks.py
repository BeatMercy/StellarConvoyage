"""A 股数据适配器测试（不依赖外网）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.data import stocks  # noqa: E402
from valuemeasure.utils.errors import DataSourceError, ValidationError  # noqa: E402


class StockDataTests(unittest.TestCase):
    def setUp(self) -> None:
        stocks.clear_cache()

    def tearDown(self) -> None:
        stocks.clear_cache()

    def test_normalize_code(self) -> None:
        info = stocks.normalize_code("600519")
        self.assertEqual(info["exchange"], "SH")
        self.assertEqual(info["secid"], "1.600519")
        self.assertEqual(info["secucode"], "600519.SH")
        self.assertEqual(stocks.normalize_code("sz300750")["exchange"], "SZ")
        self.assertEqual(stocks.normalize_code("000858.SZ")["secid"], "0.000858")
        with self.assertRaises(ValidationError):
            stocks.normalize_code("ABC")
        with self.assertRaises(ValidationError):
            stocks.normalize_code("12345")

    def test_demo_company_structure(self) -> None:
        company = stocks.demo_company("600519")
        self.assertIsNotNone(company)
        self.assertEqual(company["source"], "demo")
        self.assertGreater(company["marketCap"], 0)
        self.assertGreater(company["latestAnnual"]["netProfit"], 0)
        self.assertTrue(any(metric["available"] for metric in company["metrics"]))
        self.assertEqual(len(company["history"]), 3)
        self.assertGreater(company["suggested"]["cashFlow"], 0)
        self.assertIsNone(stocks.demo_company("999999"))

    def test_fetch_company_falls_back_to_demo(self) -> None:
        with patch.object(stocks, "_fetch_eastmoney", side_effect=DataSourceError("network down")):
            company = stocks.fetch_company("600519")
        self.assertEqual(company["source"], "demo")
        self.assertIn("network down", company["warning"] or "")

    def test_fetch_company_unknown_without_source(self) -> None:
        with patch.object(stocks, "_fetch_eastmoney", side_effect=DataSourceError("network down")):
            with self.assertRaises(DataSourceError):
                stocks.fetch_company("601999")

    def test_search_empty_query(self) -> None:
        self.assertEqual(stocks.search_stocks(""), [])


if __name__ == "__main__":
    unittest.main()
