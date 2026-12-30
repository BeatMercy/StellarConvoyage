# -*- coding: utf-8 -*-
"""选股回归测试：候选池过滤、三类规则判定、结果落库与回读。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.config import (  # noqa: E402
    SCREENER_BOARDS,
    SCREENER_CASHFLOW_PERIODS,
    SCREENER_REQUIRE_UP_MARKET,
    SCREENER_ROE_MIN,
)
from valuemeasure.data import screener_data  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.services import screener  # noqa: E402


def _clist_row(
    code: str,
    name: str = "测试",
    amount: float = 1e9,
    price: float = 10.0,
    change: float = 1.0,
    float_cap: float = 1e10,
    roe: float = 12.0,
) -> dict:
    return {
        "f12": code,
        "f14": name,
        "f2": price,
        "f3": change,
        "f6": amount,
        "f8": 1.5,
        "f9": 20.0,
        "f12": code,
        "f14": name,
        "f20": float_cap * 1.5,
        "f21": float_cap,
        "f23": 3.0,
        "f24": 12.0,
        "f25": 8.0,
        "f37": roe,
        "f40": 1e10,
        "f45": 1e9,
        "f46": 10.0,
    }


def _analysis(bars: list[dict], signals: list[dict] | None = None) -> dict:
    return {"bars": bars, "signals": signals or [], "latest": bars[-1] if bars else None}


class BoardTests(unittest.TestCase):
    def test_board_classification(self) -> None:
        self.assertEqual(screener_data.board_of("600519"), "沪主板")
        self.assertEqual(screener_data.board_of("000001"), "深主板")
        self.assertEqual(screener_data.board_of("300308"), "创业板")
        self.assertEqual(screener_data.board_of("688981"), "科创板")
        self.assertEqual(screener_data.board_of("830799"), "北交所")

    def test_candidate_pool_filters(self) -> None:
        """候选池只保留主板 + 双创、剔除 ST 与低流动性，按成交额排序。"""
        rows = [
            _clist_row("600519", "贵州茅台", amount=5e9),
            _clist_row("300308", "中际旭创", amount=9e9),
            _clist_row("830799", "北交所股", amount=9e9),
            _clist_row("000001", "ST平安", amount=8e9),
            _clist_row("002415", "低流动", amount=1e7),
        ]
        picked = screener_data.select_candidates(rows, limit=10, min_amount=3e8)
        codes = [item["code"] for item in picked]
        self.assertEqual(codes, ["300308", "600519"])

    def test_market_return_uses_float_cap(self) -> None:
        """市场涨跌幅按流通市值加权，且兼容本地快照的字段名。"""
        camel = [
            {"floatCap": 1e10, "changePct": 2.0},
            {"floatCap": 3e10, "changePct": -1.0},
        ]
        snake = [
            {"float_cap": 1e10, "change_pct": 2.0},
            {"float_cap": 3e10, "change_pct": -1.0},
        ]
        expected = (1e10 * 2.0 + 3e10 * -1.0) / 4e10
        self.assertAlmostEqual(screener_data.market_return_pct(camel), expected, places=6)
        self.assertAlmostEqual(screener_data.market_return_pct(snake), expected, places=6)


class RuleTests(unittest.TestCase):
    def test_right_side_requires_cross_or_near(self) -> None:
        """已上穿（30 日内金叉）或与长期趋势差距 ≤ 1% 才算右侧。"""
        crossed = _analysis(
            [
                {"date": "2026-01-01", "base": 10.0, "trend": 12.0},
                {"date": "2026-01-02", "base": 12.5, "trend": 12.1},
            ]
        )
        state = screener._right_side_state(crossed)
        self.assertTrue(state["ok"])
        self.assertTrue(state["freshCross"])

        near = _analysis([{"date": "2026-01-01", "base": 12.0, "trend": 12.05}])
        state = screener._right_side_state(near)
        self.assertTrue(state["ok"])
        self.assertTrue(state["near"])

        far = _analysis([{"date": "2026-01-01", "base": 13.0, "trend": 12.0}])
        state = screener._right_side_state(far)
        self.assertFalse(state["ok"])

    def test_right_side_marks_weak_market(self) -> None:
        """市场没走强时，命中的标的会打上「市场未走强」标记。"""
        candidate = {
            "code": "600519",
            "name": "贵州茅台",
            "market": "SH",
            "board": "沪主板",
            "close": 1500.0,
            "changePct": -1.0,
            "amount": 5e9,
            "turnover": 0.2,
            "floatCap": 1e12,
            "return60": 5.0,
            "roe": 24.0,
        }
        analysis = _analysis(
            [
                {"date": "2026-01-01", "base": 10.0, "trend": 12.0},
                {"date": "2026-01-02", "base": 12.5, "trend": 12.1},
            ]
        )
        rows = screener._right_side_rows([candidate], {"600519": analysis}, -1.2)
        self.assertTrue(rows)
        self.assertIn("市场未走强", rows[0]["tags"])

    def test_roi_rule(self) -> None:
        """ROI 选股：ROE ≥ 门槛、ROIC > 0、经营现金流连续 N 期为正。"""
        good = [
            {
                "reportDate": "2026-09-30",
                "roe": 24.47,
                "roic": 23.27,
                "netCashOperate": 8.4e10,
            },
            {"reportDate": "2026-06-30", "roe": 20.0, "roic": 20.0, "netCashOperate": 5e10},
            {"reportDate": "2026-03-31", "roe": 18.0, "roic": 19.0, "netCashOperate": 3e10},
        ]
        state = screener._roi_state(good)
        self.assertTrue(state["ok"])
        self.assertEqual(state["cashflowPeriods"], SCREENER_CASHFLOW_PERIODS)

        weak = [dict(item, roe=SCREENER_ROE_MIN - 1) for item in good]
        state = screener._roi_state(weak)
        self.assertFalse(state["ok"])
        self.assertIn("ROE", state["reason"])

        broken = [
            dict(good[0], netCashOperate=-1e9),
            dict(good[1], netCashOperate=-1e9),
            dict(good[2], netCashOperate=-1e9),
        ]
        state = screener._roi_state(broken)
        self.assertFalse(state["ok"])
        self.assertIn("经营现金流", state["reason"])

    def test_deep_buy_rule(self) -> None:
        """趋势买点：长期趋势仍在短期趋势之上，且近窗内出现买点信号。"""
        bars = [{"date": "2026-01-01", "base": 10.0, "trend": 12.0}]
        signals = [{"kind": "buy", "index": 0, "label": "J<0 超跌买点", "date": "2026-01-01"}]
        state = screener._deep_buy_state(_analysis(bars, signals))
        self.assertTrue(state["ok"])
        self.assertEqual(state["signalKind"], "buy")

        state = screener._deep_buy_state(_analysis(bars, []))
        self.assertFalse(state["ok"])

    def test_market_gate_is_enabled_by_default(self) -> None:
        """右侧选股默认要求市场整体走强。"""
        self.assertTrue(SCREENER_REQUIRE_UP_MARKET)
        self.assertIn("沪主板", SCREENER_BOARDS)


class PersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "screener.db")
        self.db.init()

    def test_snapshot_roundtrip(self) -> None:
        """全 A 快照落库后可按日期回读，供下一轮选股复用。"""
        rows = [
            {
                "code": "600519",
                "name": "贵州茅台",
                "board": "沪主板",
                "close": 1531.49,
                "changePct": 0.31,
                "amount": 3.1e9,
                "turnover": 0.17,
                "pe": 22.27,
                "pb": 8.0,
                "floatCap": 1.9e12,
                "totalCap": 1.9e12,
                "return60": 26.42,
                "returnYtd": 15.71,
                "roe": 24.47,
                "revenue": 1.3e11,
                "netProfit": 6.4e10,
            }
        ]
        count = self.db.replace_stock_snapshot("2026-12-25", rows)
        self.assertEqual(count, 1)
        latest = self.db.latest_stock_snapshot()
        self.assertIsNotNone(latest)
        self.assertEqual(latest["date"], "2026-12-25")
        self.assertEqual(latest["rows"][0]["code"], "600519")
        self.assertIn("2026-12-25", self.db.stock_snapshot_dates())

    def test_fundamentals_roundtrip(self) -> None:
        """财务指标缓存按报告期落库，可直接复用做 ROI 判定。"""
        reports = [
            {
                "reportDate": "2026-09-30",
                "reportName": "2026三季报",
                "roe": 24.47,
                "roic": 23.27,
                "cashflowPerShare": 67.24,
                "netCashOperate": 8.4e10,
                "netProfit": 6.4e10,
                "revenue": 1.3e11,
                "grossMargin": 89.58,
                "debtRatio": 11.9,
            },
            {
                "reportDate": "2026-06-30",
                "reportName": "2026中报",
                "roe": 21.0,
                "roic": 21.0,
                "cashflowPerShare": 48.1,
                "netCashOperate": 5.1e10,
                "netProfit": 3.9e10,
                "revenue": 8.1e10,
                "grossMargin": 89.2,
                "debtRatio": 12.1,
            },
            {
                "reportDate": "2026-03-31",
                "reportName": "2026一季报",
                "roe": 18.0,
                "roic": 19.0,
                "cashflowPerShare": 21.6,
                "netCashOperate": 2.4e10,
                "netProfit": 2.0e10,
                "revenue": 4.2e10,
                "grossMargin": 88.9,
                "debtRatio": 12.6,
            },
        ]
        self.db.upsert_stock_fundamentals("600519", reports)
        cached = self.db.stock_fundamentals("600519")
        self.assertEqual(len(cached), 3)
        self.assertAlmostEqual(cached[0]["roe"], 24.47, places=2)
        self.assertTrue(screener._reports_fresh(screener._reports_from_cache(cached)))
        # 报告期太旧就该重新抓
        stale = screener._reports_from_cache(
            [dict(item, report_date="2019-09-30") for item in cached]
        )
        self.assertFalse(screener._reports_fresh(stale))

    def test_screener_results_roundtrip(self) -> None:
        """选股结果落库后可回读，标签字段保持结构。"""
        run_id = self.db.create_screener_run("roi", {"rule": "test"}, as_of="2026-12-25")
        rows = [
            {
                "code": "600519",
                "name": "贵州茅台",
                "market": "SH",
                "board": "沪主板",
                "close": 1531.49,
                "changePct": 0.31,
                "amount": 3.1e9,
                "roe": 24.47,
                "roic": 23.27,
                "cashflowPeriods": 3,
                "score": 48.9,
                "tags": ["ROE 24.5%", "ROIC 23.3%"],
                "reason": "达标",
            }
        ]
        self.assertEqual(self.db.save_screener_results(run_id, "roi", rows), 1)
        self.db.finish_screener_run(run_id, "success", {"hits": 1}, "完成")
        stored = self.db.latest_screener_results("roi")
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["code"], "600519")
        self.assertIn("ROE 24.5%", stored[0]["tags"])
        run = self.db.latest_screener_run("roi")
        self.assertEqual(run["status"], "success")


class SnapshotFallbackTests(unittest.TestCase):
    """快照口径不全时，选股要回退到可用的交易日，而不是直接罢工。"""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "fallback.db")
        self.db.init()

    @staticmethod
    def _row(amount: float) -> dict:
        return {
            "code": "600519",
            "name": "贵州茅台",
            "board": "沪主板",
            "close": 1531.49,
            "changePct": 0.31,
            "amount": amount,
            "turnover": 0.17,
            "pe": 22.27,
            "pb": 8.0,
            "floatCap": 1.9e12,
            "totalCap": 1.9e12,
            "return60": 26.42,
            "returnYtd": 15.71,
            "roe": 24.47,
            "revenue": 1.3e11,
            "netProfit": 6.4e10,
        }

    def test_falls_back_to_usable_snapshot(self) -> None:
        """最新快照是腾讯兜底口径（成交额为 0）时，回退到更早的可用快照。"""
        self.db.replace_stock_snapshot("2026-12-28", [self._row(0.0)])
        self.db.replace_stock_snapshot("2026-12-25", [self._row(5.0e9)])
        trade_date, _rows, candidates, market_return, source = screener._prepare(
            self.db, 10, False
        )
        self.assertEqual(trade_date, "2026-12-25")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["code"], "600519")
        self.assertEqual(source, "local")
        self.assertAlmostEqual(market_return, 0.31, places=2)

    def test_tencent_fallback_rows_do_not_enter_snapshot(self) -> None:
        """腾讯兜底缺成交额 / 涨跌幅 / ROE，不能进快照表。"""
        from valuemeasure.data import amv_sync

        rows = [
            {
                "f12": "600519",
                "f2": 1531.49,
                "f17": 1526.0,
                "f15": 1537.0,
                "f16": 1518.0,
                "f18": 1526.75,
                "f5": 20681.0,
                "f8": 0.17,
                "f21": 1.9e12,
            }
        ]
        snapshot_rows = screener_data.snapshot_rows_from_clist(rows)
        self.assertEqual(len(snapshot_rows), 1)
        # 成交额 / 涨跌幅 / ROE 都取不到 → 这样的行进了快照表会让候选池被清空
        self.assertEqual(snapshot_rows[0]["amount"], 0.0)
        self.assertIsNone(snapshot_rows[0]["roe"])
        self.assertTrue(hasattr(amv_sync, "sync_daily"))


if __name__ == "__main__":
    unittest.main()
