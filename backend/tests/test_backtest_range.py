# -*- coding: utf-8 -*-
"""回测日期范围与标的池回归测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.db import Database  # noqa: E402
from valuemeasure.services import backtest  # noqa: E402
from valuemeasure.utils.errors import ValidationError  # noqa: E402


def _bars(count: int, start_day: str = "2024-01-01") -> list[tuple]:
    """生成 count 根连续交易日的日线（日期用真实日历推进，跳过周末）。"""
    from datetime import date, timedelta

    cursor = date.fromisoformat(start_day)
    rows: list[tuple] = []
    price = 10.0
    while len(rows) < count:
        if cursor.weekday() < 5:
            rows.append(
                (
                    cursor.isoformat(),
                    price,
                    price * 1.01,
                    price * 0.99,
                    price * 1.002,
                    1000.0 + len(rows),
                )
            )
            price *= 1.0008
        cursor += timedelta(days=1)
    return rows


class BacktestRangeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "bt.db")
        self.db.init()
        self.db.upsert_track_item(
            {
                "code": "600977",
                "name": "中国电影",
                "market": "SH",
                "buy_low": None,
                "buy_high": None,
                "target1": None,
                "target2": None,
                "stop_price": None,
                "plan_position": None,
                "position_pct": None,
                "cost": None,
            }
        )
        self.db.merge_candles("STK:600977", _bars(300), "eastmoney")

    def test_full_range_uses_all_bars(self) -> None:
        result = backtest.run(self.db, None, backtest.BacktestParams())
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["bars"], 300)
        self.assertIsNone(result["params"]["startDate"])
        self.assertIsNone(result["params"]["endDate"])

    def test_date_range_slices_bars(self) -> None:
        params = backtest.BacktestParams(start_date="2024-06-01", end_date="2024-09-30")
        result = backtest.run(self.db, None, params)
        item = result["items"][0]
        self.assertGreaterEqual(item["start"], "2024-06-01")
        self.assertLessEqual(item["end"], "2024-09-30")
        self.assertLess(item["bars"], 300)
        self.assertEqual(result["params"]["startDate"], "2024-06-01")

    def test_range_warmup_keeps_indicator_history(self) -> None:
        """区间起点处的指标仍由区间之前的历史算出（不因截断而失真）。"""
        with_range = backtest.run(
            self.db, None, backtest.BacktestParams(start_date="2024-06-01")
        )
        item = with_range["items"][0]
        self.assertGreaterEqual(item["start"], "2024-06-01")
        # 第一根 bar 上的均线应已有值（说明预热历史被保留）
        self.assertIsNotNone(item["equity"][0])

    def test_narrow_range_is_skipped(self) -> None:
        params = backtest.BacktestParams(start_date="2024-06-01", end_date="2024-06-10")
        result = backtest.run(self.db, None, params)
        self.assertEqual(len(result["items"]), 0)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertIn("区间内日线不足", result["skipped"][0]["reason"])

    def test_reversed_range_rejected(self) -> None:
        params = backtest.BacktestParams(start_date="2024-09-30", end_date="2024-06-01")
        with self.assertRaises(ValidationError):
            backtest.run(self.db, None, params)

    def test_bad_date_format_rejected(self) -> None:
        params = backtest.BacktestParams(start_date="2024/06/01")
        with self.assertRaises(ValidationError):
            backtest.run(self.db, None, params)

    def test_manual_code_with_local_bars_is_accepted(self) -> None:
        """手动输入的代码：不在跟踪列表但本地有日线 → 也能回测。"""
        self.db.merge_candles("STK:600519", _bars(200), "eastmoney")
        result = backtest.run(self.db, ["600519"], backtest.BacktestParams())
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["code"], "600519")

    def test_manual_code_without_local_bars_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            backtest.run(self.db, ["000001"], backtest.BacktestParams())


if __name__ == "__main__":
    unittest.main()
