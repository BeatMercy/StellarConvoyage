# -*- coding: utf-8 -*-
"""买入趋势过滤回归测试。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.db import Database  # noqa: E402
from valuemeasure.services import backtest  # noqa: E402


def _date(index: int) -> str:
    from datetime import date, timedelta

    cursor = date(2024, 1, 1)
    while index > 0:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            index -= 1
    return cursor.isoformat()


class TrendFilterTests(unittest.TestCase):
    def test_allows_only_when_base_above_trend(self) -> None:
        self.assertTrue(backtest._trend_allows_buy({"base": 10.0, "trend": 9.0}))
        self.assertFalse(backtest._trend_allows_buy({"base": 9.0, "trend": 10.0}))
        self.assertFalse(backtest._trend_allows_buy({"base": 9.0, "trend": 9.0}))

    def test_missing_lines_never_allow(self) -> None:
        """趋势线缺失（历史不够长）时一律不放行 —— 宁可少买，不猜方向。"""
        self.assertFalse(backtest._trend_allows_buy({"base": None, "trend": 9.0}))
        self.assertFalse(backtest._trend_allows_buy({"base": 10.0, "trend": None}))
        self.assertFalse(backtest._trend_allows_buy({}))

    def test_invalid_values_never_allow(self) -> None:
        self.assertFalse(backtest._trend_allows_buy({"base": "x", "trend": 9.0}))
        self.assertFalse(backtest._trend_allows_buy({"base": 10.0, "trend": "y"}))

    def test_filter_does_not_touch_sell_signals(self) -> None:
        """过滤只拦买入，S1/S2/减仓照常产生卖出决策。"""
        item = {"stop_price": None, "target1": None, "target2": None, "buy_low": None, "buy_high": None}
        sell_bar = {
            "close": 10.0,
            "base": 1.0,
            "trend": 2.0,  # base < trend，买入会被拦
            "flags": {"s1": True, "s2": False, "reduce": False, "buy": False, "probe": False, "add": False},
        }
        self.assertEqual(backtest.decide(item, sell_bar)["action"], "clear")
        buy_bar = {
            "close": 10.0,
            "base": 1.0,
            "trend": 2.0,
            "flags": {"s1": False, "s2": False, "reduce": False, "buy": True, "probe": False, "add": False},
        }
        # decide() 本身不拦截（与长期跟踪页建议保持 0 差异）
        self.assertEqual(backtest.decide(item, buy_bar)["action"], "buy")


class TrendFilterRunTests(unittest.TestCase):
    """端到端：过滤开关确实改变回测结果，且只影响买入。"""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "tf.db")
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
        # 构造锯齿行情：长期下行 + 反复剧烈反弹。
        # 反弹时短期 EMA 会短暂站上长期均线，但长期趋势仍在下移，
        # 因此「base < trend」的买入机会会出现，趋势过滤才有东西可拦。
        import random

        rng = random.Random(20240101)
        rows = []
        price = 30.0
        for index in range(320):
            if index % 17 == 0:
                # 剧烈反弹：短期均线被迅速拉起
                price *= 1.16
            elif index % 5 == 0:
                price *= 0.955
            else:
                price *= 1.0 + rng.uniform(-0.018, 0.018)
            rows.append(
                (
                    _date(index),
                    price * 0.999,
                    price * 1.012,
                    price * 0.988,
                    price,
                    1000.0 + index * 13,
                )
            )
        self.db.merge_candles("STK:600977", rows, "eastmoney")

    def test_filter_changes_trade_count(self) -> None:
        without = backtest.run(self.db, None, backtest.BacktestParams(trend_filter=False))
        with_filter = backtest.run(self.db, None, backtest.BacktestParams(trend_filter=True))
        self.assertGreaterEqual(without["items"][0]["blockedBuys"], 0)
        # 开启过滤后，被拦次数应为正（下跌段里的买入信号会被拦）
        self.assertGreater(with_filter["items"][0]["blockedBuys"], 0)

    def test_filter_param_is_echoed(self) -> None:
        result = backtest.run(self.db, None, backtest.BacktestParams(trend_filter=True))
        self.assertTrue(result["params"]["trendFilter"])

    def test_default_is_enabled(self) -> None:
        self.assertTrue(backtest.BacktestParams().trend_filter)


if __name__ == "__main__":
    unittest.main()
