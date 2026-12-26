# -*- coding: utf-8 -*-
"""信号处理逻辑比例配置回归测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.services import backtest  # noqa: E402


class SignalRatioTests(unittest.TestCase):
    def test_defaults_match_original_behaviour(self) -> None:
        """默认比例必须与回测实现初期完全一致（现在是带符号的）。"""
        self.assertEqual(backtest.BacktestParams().s1_pct, -100)
        self.assertEqual(backtest.BacktestParams().b1_pct, 50)
        self.assertEqual(backtest.BacktestParams().add_pct, 100)
        self.assertEqual(backtest.BacktestParams().reduce_pct, -50)
        self.assertEqual(
            backtest.BacktestParams().signal_ratios(),
            {"s1": -1.0, "b1": 0.5, "add": 1.0, "reduce": -0.5},
        )

    def test_ratios_are_clamped(self) -> None:
        params = backtest.BacktestParams(
            s1_pct=150, b1_pct=-120, add_pct=200, reduce_pct=-5
        )
        self.assertEqual(
            params.signal_ratios(),
            {"s1": 1.0, "b1": -1.0, "add": 1.0, "reduce": -0.05},
        )

    def test_decide_uses_configured_ratios(self) -> None:
        item = {
            "stop_price": None,
            "target1": None,
            "target2": None,
            "buy_low": None,
            "buy_high": None,
        }
        # 正数 = 加仓（buy），负数 = 减仓（reduce / clear）
        ratios = {"s1": -0.5, "b1": 0.2, "add": 0.8, "reduce": -0.3}
        s1_bar = {"close": 10.0, "flags": {"s1": True}}
        s1 = backtest.decide(item, s1_bar, ratios)
        self.assertEqual(s1["action"], "reduce")
        self.assertEqual(s1["ratio"], 0.5)

        reduce_bar = {"close": 10.0, "flags": {"reduce": True}}
        self.assertEqual(backtest.decide(item, reduce_bar, ratios)["ratio"], 0.3)

        buy_bar = {"close": 10.0, "flags": {"buy": True}}
        self.assertEqual(backtest.decide(item, buy_bar, ratios)["ratio"], 0.2)

        add_bar = {"close": 10.0, "flags": {"add": True}}
        self.assertEqual(backtest.decide(item, add_bar, ratios)["ratio"], 0.8)

    def test_zero_ratio_is_preserved(self) -> None:
        """比例配成 0 时必须真的不操作，不能被 or 兜底成默认值。"""
        item = {
            "stop_price": None,
            "target1": None,
            "target2": None,
            "buy_low": None,
            "buy_high": None,
        }
        ratios = {"s1": 0.0, "b1": 0.0, "add": 0.0, "reduce": 0.0}
        buy_bar = {"close": 10.0, "flags": {"buy": True}}
        self.assertEqual(backtest.decide(item, buy_bar, ratios)["ratio"], 0.0)
        self.assertEqual(backtest.decide(item, buy_bar, ratios)["action"], "hold")
        reduce_bar = {"close": 10.0, "flags": {"reduce": True}}
        self.assertEqual(backtest.decide(item, reduce_bar, ratios)["ratio"], 0.0)

    def test_decide_without_ratios_keeps_defaults(self) -> None:
        """不传比例时必须与长期跟踪页建议保持 0 差异。"""
        item = {
            "stop_price": None,
            "target1": None,
            "target2": None,
            "buy_low": None,
            "buy_high": None,
        }
        buy_bar = {"close": 10.0, "flags": {"buy": True}}
        self.assertEqual(backtest.decide(item, buy_bar)["ratio"], 0.5)
        s1_bar = {"close": 10.0, "flags": {"s1": True}}
        self.assertEqual(backtest.decide(item, s1_bar)["ratio"], 1.0)
        reduce_bar = {"close": 10.0, "flags": {"reduce": True}}
        self.assertEqual(backtest.decide(item, reduce_bar)["ratio"], 0.5)
        add_bar = {"close": 10.0, "flags": {"add": True}}
        self.assertEqual(backtest.decide(item, add_bar)["ratio"], 1.0)

    def test_s2_always_full_exit(self) -> None:
        """S2 二次派发不随配置变化，仍是清仓。"""
        item = {
            "stop_price": None,
            "target1": None,
            "target2": None,
            "buy_low": None,
            "buy_high": None,
        }
        bar = {"close": 10.0, "flags": {"s2": True}}
        self.assertEqual(backtest.decide(item, bar, {"s1": 0.1})["ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
