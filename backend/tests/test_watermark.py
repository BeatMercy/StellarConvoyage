"""水位分级、MWI 与联动矩阵测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.engine import regime, watermark  # noqa: E402


class WatermarkTests(unittest.TestCase):
    def test_zone_boundaries(self) -> None:
        self.assertEqual(watermark.zone_for_rate(0.010).level, 1)
        self.assertEqual(watermark.zone_for_rate(0.0149).level, 1)
        self.assertEqual(watermark.zone_for_rate(0.0150).level, 2)
        self.assertEqual(watermark.zone_for_rate(0.0299).level, 2)
        self.assertEqual(watermark.zone_for_rate(0.0300).level, 3)
        self.assertEqual(watermark.zone_for_rate(0.0449).level, 3)
        self.assertEqual(watermark.zone_for_rate(0.0450).level, 4)
        self.assertEqual(watermark.zone_for_rate(0.0600).level, 4)

    def test_25bp_impact_matches_theory_bands(self) -> None:
        self.assertAlmostEqual(watermark.impact_per_25bp(0.0125), -20.0, places=2)
        self.assertAlmostEqual(watermark.impact_per_25bp(0.0225), -11.11, places=2)
        self.assertAlmostEqual(watermark.impact_per_25bp(0.0375), -6.67, places=2)
        self.assertAlmostEqual(watermark.impact_per_25bp(0.0500), -5.0, places=2)
        self.assertIsNone(watermark.impact_per_25bp(0.0))

    def test_sensitivity_coefficient(self) -> None:
        self.assertAlmostEqual(watermark.sensitivity_coefficient(0.05), 20.0)

    def test_mwi_is_bounded_and_directional(self) -> None:
        loose = watermark.compute_mwi(0.010, 0.12, 0.025)
        tight = watermark.compute_mwi(0.060, -0.02, 0.080)
        self.assertGreaterEqual(loose["value"], 0)
        self.assertLessEqual(tight["value"], 100)
        self.assertLess(loose["value"], tight["value"])

        low_growth = watermark.compute_mwi(0.04, -0.01, 0.04)
        high_growth = watermark.compute_mwi(0.04, 0.15, 0.04)
        self.assertGreater(low_growth["value"], high_growth["value"])

    def test_mwi_components_sum_to_value(self) -> None:
        mwi = watermark.compute_mwi(0.0425, 0.08, 0.036)
        total = sum(item["contribution"] for item in mwi["components"]) + mwi["offset"]
        self.assertAlmostEqual(total, mwi["value"], delta=0.05)

    def test_water_level_table(self) -> None:
        table = watermark.water_level_table()
        self.assertEqual(len(table), 4)
        self.assertEqual([zone["level"] for zone in table], [1, 2, 3, 4])
        self.assertTrue(all("strategy" in zone for zone in table))


class RegimeTests(unittest.TestCase):
    def test_double_kill(self) -> None:
        result = regime.classify(rate_change_bp=30, earnings_change=-0.8)
        self.assertEqual(result["code"], "double_kill")
        self.assertEqual(result["severity"], 4)
        self.assertEqual(result["rateLabel"], "上行")
        self.assertEqual(result["earningsLabel"], "下修")

    def test_double_click(self) -> None:
        result = regime.classify(rate_change_bp=-40, earnings_change=0.9)
        self.assertEqual(result["code"], "double_click")
        self.assertEqual(result["tone"], "opportunity")

    def test_pure_derating(self) -> None:
        result = regime.classify(rate_change_bp=12, earnings_change=0.5)
        self.assertEqual(result["code"], "pure_derating")

    def test_neutral(self) -> None:
        result = regime.classify(rate_change_bp=1, earnings_change=0.05)
        self.assertEqual(result["code"], "neutral_watch")
        self.assertEqual(result["severity"], 1)

    def test_matrix_shape_and_active_cell(self) -> None:
        result = regime.classify(rate_change_bp=25, earnings_change=-0.5)
        self.assertEqual(len(result["matrix"]), 3)
        self.assertTrue(all(len(row["cells"]) == 3 for row in result["matrix"]))
        actives = [cell for row in result["matrix"] for cell in row["cells"] if cell["active"]]
        self.assertEqual(len(actives), 1)
        self.assertEqual(actives[0]["code"], "double_kill")


if __name__ == "__main__":
    unittest.main()
