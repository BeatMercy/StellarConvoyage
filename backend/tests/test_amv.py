"""0AMV 截图数字化数据测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.data import amv  # noqa: E402


class AmvDataTests(unittest.TestCase):
    def test_points_loaded(self) -> None:
        points = amv.load_points()
        self.assertEqual(len(points), 211)
        self.assertEqual(points[0][0], "2025-12-30")
        self.assertEqual(points[-1][0], "2026-11-16")
        self.assertTrue(all(value > 0 for _, value in points))
        self.assertEqual(points, sorted(points))

    def test_meta(self) -> None:
        meta = amv.meta()
        self.assertEqual(meta["count"], 211)
        self.assertEqual(meta["source"], "compass_screenshot")
        self.assertEqual(meta["first"], "2025-12-30")
        self.assertEqual(meta["last"], "2026-11-16")

    def test_model_points_loaded(self) -> None:
        points = amv.load_model_points()
        self.assertGreaterEqual(len(points), 4000)
        self.assertEqual(points[0][0], "2010-01-04")
        self.assertEqual(points[-1][0], "2026-11-16")
        self.assertTrue(all(value > 0 for _, value in points))

    def test_model_fit(self) -> None:
        fit = amv.load_fit()
        self.assertIsNotNone(fit)
        self.assertGreater(fit["train"]["r2"], 0.9)
        self.assertIsNotNone(fit["validation"])
        self.assertEqual(fit["validation"]["commonDays"], 211)
        self.assertAlmostEqual(fit["validation"]["generatedLast"], 139554.85, places=2)

    def test_screenshot_ohlc(self) -> None:
        rows = amv.load_ohlc("screenshot")
        self.assertEqual(len(rows), 211)
        self.assertEqual(rows[0][0], "2025-12-30")
        for _, open_, high, low, close in rows:
            self.assertGreaterEqual(high, max(open_, close))
            self.assertLessEqual(low, min(open_, close))

    def test_clean_ohlc_clamps_runaway_wicks(self) -> None:
        """截图期的假影线（吃到相邻 K 线/均线像素）要被截断，实体和收盘保持不变。"""
        cleaned = amv.clean_ohlc([("2026-01-06", 100.0, 140.0, 60.0, 105.0)])
        _, open_, high, low, close = cleaned[0]
        limit = (105.0 - 100.0) * 0.15 + 105.0 * 0.001
        self.assertEqual((open_, close), (100.0, 105.0))
        self.assertAlmostEqual(high, 105.0 + limit, places=2)
        self.assertAlmostEqual(low, 100.0 - limit, places=2)

    def test_clean_ohlc_keeps_small_wicks(self) -> None:
        cleaned = amv.clean_ohlc([("2026-01-07", 100.0, 105.5, 99.5, 105.0)])
        _, _, high, low, _ = cleaned[0]
        self.assertAlmostEqual(high, 105.5, places=2)
        self.assertAlmostEqual(low, 99.5, places=2)


if __name__ == "__main__":
    unittest.main()
