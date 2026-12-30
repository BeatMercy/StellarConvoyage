# -*- coding: utf-8 -*-
"""DCBP 底部反转选股：指数成分股解析、规则命中、落库与每日定时判定。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure import config  # noqa: E402
from valuemeasure.data import screener_data  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.services import screener, tasks  # noqa: E402
from valuemeasure.utils.errors import ValidationError  # noqa: E402


INDEX_HTML = """
<table id="NewStockTable">
  <tr><td><div align="center">601136</div></td>
      <td><div align="center"><a href="/x" target="_blank">首创证券</a></div></td>
      <td><div align="center">2026-12-14</div></td></tr>
  <tr class="tr_2"><td><div align="center">300302</div></td>
      <td><div align="center"><a href="/y" target="_blank">同有科技</a></div></td>
      <td><div align="center">2026-12-14</div></td></tr>
</table>
<div>当前页是第1页,共13页 下一页</div>
"""


class IndexConstituentTests(unittest.TestCase):
    def test_parse_index_constituents(self) -> None:
        """新浪成分页：代码 / 名称 / 纳入日期 + 总页数。"""
        rows, pages = screener_data.parse_index_constituents(INDEX_HTML)
        self.assertEqual(pages, 13)
        self.assertEqual(
            rows,
            [
                {"code": "601136", "name": "首创证券", "inDate": "2026-12-14"},
                {"code": "300302", "name": "同有科技", "inDate": "2026-12-14"},
            ],
        )

    def test_index_candidates_dedupe_and_drop_st(self) -> None:
        """两个指数成分合并去重，剔除 ST / 退市整理。"""

        def fake(index_code: str, *args, **kwargs):
            if index_code == "000905":
                return [
                    {"code": "601136", "name": "首创证券"},
                    {"code": "600001", "name": "*ST 示例"},
                    {"code": "600002", "name": "示例退"},
                ]
            return [
                {"code": "601136", "name": "首创证券"},  # 与中证500 重复
                {"code": "300302", "name": "同有科技"},
            ]

        with patch.object(screener_data, "fetch_index_constituents", side_effect=fake):
            candidates, universe = screener._index_candidates()
        self.assertEqual(universe, "中证500+中证1000")
        self.assertEqual([item["code"] for item in candidates], ["601136", "300302"])
        self.assertEqual(candidates[0]["board"], "沪主板")
        self.assertEqual(candidates[1]["market"], "SZ")

    def test_index_candidates_survive_single_source_failure(self) -> None:
        """一个指数抓不到时，只用另一个指数的成分继续跑。"""

        def fake(index_code: str, *args, **kwargs):
            if index_code == "000905":
                raise RuntimeError("网络不可达")
            return [{"code": "300302", "name": "同有科技"}]

        with patch.object(screener_data, "fetch_index_constituents", side_effect=fake):
            candidates, universe = screener._index_candidates()
        self.assertEqual(universe, "中证1000")
        self.assertEqual(len(candidates), 1)


def _analysis(div: bool, all_flag: bool, dc: float = -0.21, depth: float = -0.52) -> dict:
    bars = [
        {"date": "2026-12-28", "close": 10.5, "dc": depth, "base": 10.4, "trend": 10.9, "j": 12.0},
        {
            "date": "2026-12-29",
            "close": 10.0,
            "dc": dc,
            "dcbpDiv": div,
            "dcbpAll": all_flag,
            "base": 10.3,
            "trend": 10.8,
            "j": 8.0,
        },
    ]
    return {"bars": bars, "signals": [], "latest": bars[-1]}


class DcbpRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.candidates = [
            {"code": "601136", "name": "首创证券", "market": "SH", "board": "沪主板"},
            {"code": "300302", "name": "同有科技", "market": "SZ", "board": "创业板"},
        ]

    def test_only_today_signal_enters_pool(self) -> None:
        """只有最后一根（今日收盘）出信号的标的才入选。"""
        analyses = {
            "601136": _analysis(True, True),
            "300302": _analysis(False, True),  # 只在「不要求背离」时成立
        }
        rows = screener._dcbp_rows(self.candidates, analyses, require_div=True)
        self.assertEqual([row["code"] for row in rows], ["601136"])
        self.assertIn("底背离", rows[0]["tags"])
        self.assertEqual(rows[0]["close"], 10.0)
        self.assertAlmostEqual(rows[0]["changePct"], -4.76, places=2)
        self.assertGreater(rows[0]["score"], 0)

    def test_divergence_switch_widens_pool(self) -> None:
        """关掉背离要求后，只满足「0 轴下方拐头」的标的也入选。"""
        analyses = {
            "601136": _analysis(True, True, depth=-0.40),
            "300302": _analysis(False, True, depth=-0.80),
        }
        strict = screener._dcbp_rows(self.candidates, analyses, require_div=True)
        loose = screener._dcbp_rows(self.candidates, analyses, require_div=False)
        self.assertEqual([row["code"] for row in strict], ["601136"])
        # 排序：拐头前动量越深越靠前
        self.assertEqual([row["code"] for row in loose], ["300302", "601136"])
        self.assertIn("未要求背离", loose[0]["tags"])


class DcbpRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.db = Database(Path(self.tmp) / "dcbp.db")
        self.db.init()

    def test_run_persists_hits(self) -> None:
        """跑一轮 dcbp：命中落库、状态与候选池写进运行记录。"""
        candidates = [
            {"code": "601136", "name": "首创证券", "market": "SH", "board": "沪主板"},
            {"code": "300302", "name": "同有科技", "market": "SZ", "board": "创业板"},
        ]
        bars_map = {item["code"]: {"code": item["code"], "bars": [{}, {}]} for item in candidates}

        def fake_analyze(candidate, bars):
            return _analysis(candidate["code"] == "601136", True)

        with patch.object(screener, "_index_candidates", return_value=(candidates, "中证500+中证1000")), \
             patch.object(screener, "_load_bars", return_value=bars_map), \
             patch.object(screener, "_analyze", side_effect=fake_analyze):
            payload = screener.run(self.db, ["dcbp"])

        self.assertEqual(payload["asOf"], "2026-12-29")
        self.assertEqual(payload["candidates"], 2)
        self.assertEqual([row["code"] for row in payload["results"]["dcbp"]], ["601136"])
        stored = self.db.latest_screener_results("dcbp")
        self.assertEqual(len(stored), 1)
        self.assertIn("底部反转", stored[0]["tags"])
        run = self.db.latest_screener_run("dcbp")
        self.assertEqual(run["status"], "success")
        self.assertEqual(run["params"]["universe"], "中证500+中证1000")
        self.assertTrue(run["params"]["requireDivergence"])


class TaskCatalogTests(unittest.TestCase):
    """任务管理：目录、自动/手动标记与手动触发。"""

    def test_catalog_covers_sync_and_screeners(self) -> None:
        keys = {task["key"] for task in tasks.TASKS}
        self.assertIn("market-sync", keys)
        self.assertIn("screener-dcbp", keys)
        for task in tasks.TASKS:
            self.assertTrue(task["label"])
            self.assertTrue(task["schedule"])
        dcbp = tasks.TASK_BY_KEY["screener-dcbp"]
        self.assertFalse(dcbp["auto"])
        self.assertEqual(dcbp["groupKey"], "screener:dcbp")

    def test_trigger_runs_screener_in_background(self) -> None:
        tmp = tempfile.mkdtemp()
        db = Database(Path(tmp) / "task.db")
        db.init()
        runner = tasks.TaskRunner(db)
        with patch.object(screener, "run", return_value={"candidates": 10, "results": {"dcbp": [1, 2]}}) as run:
            outcome = runner.run("screener-dcbp")
            self.assertTrue(outcome["accepted"])
            for _ in range(50):
                if not runner.is_running("screener-dcbp"):
                    break
                time.sleep(0.05)
            self.assertEqual(run.call_count, 1)
        self.assertIn("命中 2 只", runner.state("screener-dcbp")["message"])

    def test_unknown_task_rejected(self) -> None:
        tmp = tempfile.mkdtemp()
        db = Database(Path(tmp) / "task2.db")
        db.init()
        runner = tasks.TaskRunner(db)
        with self.assertRaises(ValidationError):
            runner.run("not-a-task")


if __name__ == "__main__":
    unittest.main()
