# -*- coding: utf-8 -*-
"""带符号信号比例 + 趋势线穿越策略回归测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.services import backtest  # noqa: E402


ITEM = {
    "stop_price": None,
    "target1": None,
    "target2": None,
    "buy_low": None,
    "buy_high": None,
}


class SignedRatioTests(unittest.TestCase):
    def test_defaults_are_signed_and_equivalent(self) -> None:
        """默认值带符号，且映射回原来的 action + ratio（与改造前一致）。"""
        params = backtest.BacktestParams()
        self.assertEqual(params.s1_pct, -100)
        self.assertEqual(params.b1_pct, 50)
        self.assertEqual(params.add_pct, 100)
        self.assertEqual(params.reduce_pct, -50)
        self.assertEqual(
            params.signal_ratios(),
            {"s1": -1.0, "b1": 0.5, "add": 1.0, "reduce": -0.5},
        )

    def test_signed_ratios_are_clamped_keeping_sign(self) -> None:
        params = backtest.BacktestParams(
            s1_pct=150, b1_pct=-120, add_pct=200, reduce_pct=-5
        )
        # 超出范围一律夹到 ±100%，符号保持不变
        self.assertEqual(
            params.signal_ratios(),
            {"s1": 1.0, "b1": -1.0, "add": 1.0, "reduce": -0.05},
        )

    def test_positive_ratio_means_add(self) -> None:
        decision = backtest.decide(
            ITEM, {"close": 10.0, "flags": {"buy": True}}, {"b1": 0.5}
        )
        self.assertEqual(decision["action"], "buy")
        self.assertEqual(decision["ratio"], 0.5)

    def test_negative_ratio_means_reduce(self) -> None:
        decision = backtest.decide(
            ITEM, {"close": 10.0, "flags": {"reduce": True}}, {"reduce": -0.3}
        )
        self.assertEqual(decision["action"], "reduce")
        self.assertEqual(decision["ratio"], 0.3)

    def test_negative_full_ratio_means_clear(self) -> None:
        decision = backtest.decide(
            ITEM, {"close": 10.0, "flags": {"s1": True}}, {"s1": -1.0}
        )
        self.assertEqual(decision["action"], "clear")
        self.assertEqual(decision["ratio"], 1.0)

    def test_zero_ratio_means_no_action(self) -> None:
        for flag, key in (("buy", "b1"), ("s1", "s1"), ("reduce", "reduce"), ("add", "add")):
            ratios = {"b1": 0, "s1": 0, "reduce": 0, "add": 0}
            decision = backtest.decide(ITEM, {"close": 10.0, "flags": {flag: True}}, ratios)
            self.assertEqual(decision["action"], "hold", flag)
            self.assertEqual(decision["ratio"], 0.0, flag)

    def test_default_decide_matches_original_behaviour(self) -> None:
        """不传比例时，decide 与改造前完全一致。"""
        s1 = backtest.decide(ITEM, {"close": 10.0, "flags": {"s1": True}})
        self.assertEqual(s1["action"], "clear")
        self.assertEqual(s1["ratio"], 1.0)
        reduce = backtest.decide(ITEM, {"close": 10.0, "flags": {"reduce": True}})
        self.assertEqual(reduce["action"], "reduce")
        self.assertEqual(reduce["ratio"], 0.5)
        buy = backtest.decide(ITEM, {"close": 10.0, "flags": {"buy": True}})
        self.assertEqual(buy["action"], "buy")
        self.assertEqual(buy["ratio"], 0.5)
        add = backtest.decide(ITEM, {"close": 10.0, "flags": {"add": True}})
        self.assertEqual(add["action"], "buy")
        self.assertEqual(add["ratio"], 1.0)

    def test_s2_always_full_exit(self) -> None:
        decision = backtest.decide(ITEM, {"close": 10.0, "flags": {"s2": True}}, {"s1": 0.1})
        self.assertEqual(decision["action"], "clear")
        self.assertEqual(decision["ratio"], 1.0)


class TrendCrossTests(unittest.TestCase):
    def test_detect_up_cross(self) -> None:
        prev = {"base": 9.0, "trend": 10.0, "close": 9.5}
        cur = {"base": 11.0, "trend": 10.0, "close": 10.5}
        self.assertEqual(backtest._detect_trend_cross(cur, prev, "base"), "up")

    def test_detect_down_cross(self) -> None:
        prev = {"base": 11.0, "trend": 10.0, "close": 10.5}
        cur = {"base": 9.0, "trend": 10.0, "close": 9.5}
        self.assertEqual(backtest._detect_trend_cross(cur, prev, "base"), "down")

    def test_no_cross_when_relationship_unchanged(self) -> None:
        prev = {"base": 11.0, "trend": 10.0, "close": 11.0}
        cur = {"base": 12.0, "trend": 10.0, "close": 12.0}
        self.assertIsNone(backtest._detect_trend_cross(cur, prev, "base"))

    def test_trend_line_rising_does_not_fake_cross(self) -> None:
        """趋势线本身抬升时，不应误判为穿越。"""
        prev = {"base": 9.9, "trend": 10.0, "close": 9.9}
        cur = {"base": 10.1, "trend": 10.2, "close": 10.1}
        self.assertIsNone(backtest._detect_trend_cross(cur, prev, "base"))

    def test_close_basis(self) -> None:
        prev = {"base": 9.0, "trend": 10.0, "close": 9.5}
        cur = {"base": 9.2, "trend": 10.0, "close": 10.5}
        self.assertEqual(backtest._detect_trend_cross(cur, prev, "close"), "up")
        self.assertIsNone(backtest._detect_trend_cross(cur, prev, "base"))

    def test_missing_lines_no_cross(self) -> None:
        self.assertIsNone(backtest._detect_trend_cross({"base": 1.0}, {"base": 2.0}, "base"))
        self.assertIsNone(backtest._detect_trend_cross({"base": 1.0, "trend": 1.0}, None, "base"))


if __name__ == "__main__":
    unittest.main()
