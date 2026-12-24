"""交易前必看（经验总结）：案例清单装配与静态资源路由的单元测试（不依赖网络）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure import config  # noqa: E402
from valuemeasure.services import lessons  # noqa: E402
from valuemeasure.utils.errors import NotFoundError  # noqa: E402


class ManifestSandbox:
    """把 config 的文档目录临时指向一个自建仓库结构。"""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.docs = self.root / "docs"
        self.conclude = self.docs / "TradeConclude"
        (self.conclude / "case-a").mkdir(parents=True)
        (self.conclude / "case-a" / "shot.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        self._original = (config.DOCS_DIR, config.TRADE_CONCLUDE_DIR)
        config.DOCS_DIR = self.docs
        config.TRADE_CONCLUDE_DIR = self.conclude

    def write_manifest(self, payload: dict | str) -> None:
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        (self.conclude / "index.json").write_text(text, encoding="utf-8")

    def close(self) -> None:
        config.DOCS_DIR, config.TRADE_CONCLUDE_DIR = self._original
        self._tmp.cleanup()


def _manifest() -> dict:
    return {
        "title": "交易前必看 · 经验总结",
        "subtitle": "相同的买点原则，不同的后续走势",
        "updatedAt": "2026-12-10",
        "tips": ["B1 只是位置提醒，不是反转确认。", "  ", "跌破前低＝下跌中继，不接。"],
        "principles": [{"id": "p1", "name": "BBI / KDJ", "formulas": ["B1：J < 0"]}],
        "cases": [
            {
                "id": "case-a",
                "title": "破前低 vs 未破前低",
                "dir": "case-a",
                "stock": {"code": "688126", "name": "沪硅产业", "board": "科创板"},
                "signals": [
                    {
                        "id": "s1",
                        "date": "2026-10-08",
                        "type": "break",
                        "price": 21.36,
                        "prevLow": 22.0,
                        "indicator": {"base": 23.73, "trend": 24.74, "bbi": 23.45},
                        "outcome": {"from": 21.36, "to": 16.22, "changePct": -24.1},
                        "charts": [{"file": "shot.jpg", "caption": "破前低"}],
                    },
                    {
                        "id": "s2",
                        "date": "2026-11-26",
                        "type": "hold",
                        "price": 17.9,
                        "prevLow": 16.22,
                        "outcome": {"from": 17.9, "to": 24.1, "changePct": 34.6},
                        "charts": [{"file": "missing.jpg", "caption": "缺失图"}],
                    },
                ],
                "summaryChart": {"file": "shot.jpg", "caption": "走势总结"},
                "conclusion": {"title": "经验结论", "rules": [], "checklist": ["先看前低"]},
            }
        ],
    }


class LessonsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sandbox = ManifestSandbox()

    def tearDown(self) -> None:
        self.sandbox.close()

    def test_list_payload_reports_cases_and_principles(self) -> None:
        self.sandbox.write_manifest(_manifest())
        payload = lessons.list_payload()
        self.assertEqual(payload["title"], "交易前必看 · 经验总结")
        self.assertEqual(payload["count"], 1)
        self.assertEqual(len(payload["principles"]), 1)
        case = payload["cases"][0]
        self.assertEqual(case["id"], "case-a")
        self.assertEqual(case["signalCount"], 2)
        # 列表不带截图，减小首屏载荷
        self.assertNotIn("charts", case["signals"][0])

    def test_tips_feed_the_hover_carousel(self) -> None:
        self.sandbox.write_manifest(_manifest())
        tips = lessons.list_payload()["tips"]
        # 空白条目被过滤，其余按原顺序保留
        self.assertEqual(tips, ["B1 只是位置提醒，不是反转确认。", "跌破前低＝下跌中继，不接。"])

    def test_tips_default_to_empty_list(self) -> None:
        payload = _manifest()
        payload.pop("tips")
        self.sandbox.write_manifest(payload)
        self.assertEqual(lessons.list_payload()["tips"], [])
        # 清单缺失时同样返回空列表，前端浮层静默不展示
        (self.sandbox.conclude / "index.json").unlink()
        self.assertEqual(lessons.list_payload()["tips"], [])

    def test_case_payload_resolves_assets(self) -> None:
        self.sandbox.write_manifest(_manifest())
        detail = lessons.case_payload("case-a")
        chart = detail["signals"][0]["charts"][0]
        self.assertTrue(chart["available"])
        self.assertTrue(chart["url"].startswith("/docs/TradeConclude/case-a/"))
        self.assertEqual(chart["path"], "TradeConclude/case-a/shot.jpg")
        # 缺失文件不抛错，只标记 available=False
        self.assertFalse(detail["signals"][1]["charts"][0]["available"])
        self.assertTrue(detail["summaryChart"]["available"])
        self.assertEqual(detail["conclusion"]["checklist"], ["先看前低"])

    def test_case_payload_rejects_unknown_id(self) -> None:
        self.sandbox.write_manifest(_manifest())
        with self.assertRaises(NotFoundError):
            lessons.case_payload("nope")
        with self.assertRaises(NotFoundError):
            lessons.case_payload("")

    def test_asset_url_quotes_non_ascii(self) -> None:
        payload = _manifest()
        payload["cases"][0]["dir"] = "同长趋势"
        (self.sandbox.conclude / "同长趋势").mkdir()
        (self.sandbox.conclude / "同长趋势" / "走势总结.jpg").write_bytes(b"\xff\xd8fake")
        payload["cases"][0]["summaryChart"] = {"file": "走势总结.jpg"}
        self.sandbox.write_manifest(payload)
        chart = lessons.case_payload("case-a")["summaryChart"]
        self.assertTrue(chart["available"])
        self.assertNotIn("同长", chart["url"])
        self.assertIn("%E5%90%8C", chart["url"])
        self.assertTrue(chart["url"].endswith(".jpg"))

    def test_missing_or_broken_manifest_degrades(self) -> None:
        # 没有清单文件
        self.assertEqual(lessons.list_payload()["count"], 0)
        # 清单损坏
        self.sandbox.write_manifest("{ not json")
        payload = lessons.list_payload()
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["cases"], [])
        # 清单不是对象
        self.sandbox.write_manifest("[1, 2, 3]")
        self.assertEqual(lessons.list_payload()["count"], 0)

    def test_change_pct_rounded(self) -> None:
        payload = _manifest()
        payload["cases"][0]["signals"][0]["outcome"]["changePct"] = -24.123456
        self.sandbox.write_manifest(payload)
        detail = lessons.case_payload("case-a")
        self.assertEqual(detail["signals"][0]["outcome"]["changePct"], -24.12)

    def test_real_repository_manifest_loads(self) -> None:
        """仓库自带的 docs/TradeConclude/index.json 必须可被解析。"""
        docs = Path(__file__).resolve().parents[2] / "docs"
        original = (config.DOCS_DIR, config.TRADE_CONCLUDE_DIR)
        try:
            config.DOCS_DIR = docs
            config.TRADE_CONCLUDE_DIR = docs / "TradeConclude"
            payload = lessons.list_payload()
            self.assertGreaterEqual(payload["count"], 1)
            self.assertTrue(payload["tips"], "仓库清单应提供悬浮轮播用的 tips")
            first = payload["cases"][0]
            self.assertTrue(first["signals"])
            detail = lessons.case_payload(first["id"])
            self.assertTrue(detail["conclusion"]["rules"])
            self.assertTrue(detail["conclusion"]["checklist"])
            for signal in detail["signals"]:
                self.assertIn(signal["type"], {"break", "hold"})
                for chart in signal["charts"]:
                    self.assertTrue(chart["available"], chart["path"])
        finally:
            config.DOCS_DIR, config.TRADE_CONCLUDE_DIR = original


if __name__ == "__main__":
    unittest.main()
