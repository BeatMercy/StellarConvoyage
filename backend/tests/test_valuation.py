"""估值引擎单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.engine.valuation import (  # noqa: E402
    Assumptions,
    build_from_paths,
    evaluate,
    growth_path,
    rate_path,
    sensitivity_heatmap,
    valuation_curve,
)
from valuemeasure.utils.errors import ValidationError  # noqa: E402


def perpetuity_assumptions(rate: float = 0.05) -> Assumptions:
    return Assumptions(
        cash_flow=100.0,
        horizon=1,
        near_term_growth=0.0,
        high_growth_years=0,
        terminal_growth=0.0,
        risk_premium=0.0,
        base_rate=rate,
        target_rate=rate,
        path_shape="static",
    )


class ValuationTests(unittest.TestCase):
    def test_perpetuity_equivalence(self) -> None:
        result = evaluate(perpetuity_assumptions(0.05))
        # CF / r = 100 / 0.05 = 2000，1 年显式期 + 终端价值应等价
        self.assertAlmostEqual(result["summary"]["value"], 2000.0, places=4)
        self.assertAlmostEqual(result["summary"]["multiple"], 20.0, places=4)

    def test_rate_up_reduces_value(self) -> None:
        low = evaluate(perpetuity_assumptions(0.04))["summary"]["value"]
        high = evaluate(perpetuity_assumptions(0.06))["summary"]["value"]
        self.assertGreater(low, high)

    def test_effective_duration_of_perpetuity(self) -> None:
        result = evaluate(perpetuity_assumptions(0.05))
        # 永续年金有效久期 ≈ 1 / y = 20 年
        self.assertAlmostEqual(result["summary"]["duration"], 20.0, delta=0.2)

    def test_25bp_impact_is_non_linear(self) -> None:
        low_rate = evaluate(perpetuity_assumptions(0.0125))
        high_rate = evaluate(perpetuity_assumptions(0.05))
        self.assertLess(low_rate["summary"]["impact25UpPct"], -15.0)
        self.assertLess(high_rate["summary"]["impact25UpPct"], -4.0)
        self.assertGreater(high_rate["summary"]["impact25UpPct"], -5.5)

    def test_terminal_growth_must_be_below_discount_rate(self) -> None:
        with self.assertRaises(ValidationError):
            evaluate(
                Assumptions(
                    cash_flow=100.0,
                    horizon=5,
                    near_term_growth=0.02,
                    high_growth_years=2,
                    terminal_growth=0.06,
                    risk_premium=0.0,
                    base_rate=0.03,
                    target_rate=0.03,
                    path_shape="static",
                )
            )

    def test_invalid_path_shape_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Assumptions.from_payload({"pathShape": "parabola"})

    def test_rate_path_shapes(self) -> None:
        self.assertAlmostEqual(rate_path(0.04, 0.02, "linear", 4)[-1], 0.02)
        self.assertEqual(rate_path(0.04, 0.02, "immediate", 4), [0.02] * 4)
        self.assertEqual(rate_path(0.04, 0.02, "static", 4), [0.04] * 4)

    def test_growth_path_fades_to_terminal(self) -> None:
        path = growth_path(0.20, 0.02, 5, 10)
        self.assertAlmostEqual(path[0], 0.20)
        self.assertAlmostEqual(path[-1], 0.02)
        self.assertTrue(all(path[i] >= path[i + 1] for i in range(len(path) - 1)))

    def test_curve_is_downward_sloping(self) -> None:
        assumptions = Assumptions(cash_flow=100, base_rate=0.05, target_rate=0.05, path_shape="static")
        curve = valuation_curve(assumptions)
        values = [point["value"] for point in curve if point["value"] is not None]
        self.assertGreater(len(values), 20)
        self.assertGreater(values[0], values[-1])
        self.assertTrue(all(values[i] >= values[i + 1] for i in range(len(values) - 1)))

    def test_heatmap_dimensions(self) -> None:
        heatmap = sensitivity_heatmap(Assumptions(cash_flow=100, base_rate=0.05, target_rate=0.05, path_shape="static"))
        self.assertEqual(len(heatmap["rates"]), 33)
        self.assertEqual(len(heatmap["growths"]), 19)
        self.assertEqual(len(heatmap["values"]), 19)
        flat = [value for row in heatmap["values"] for value in row if value is not None]
        self.assertTrue(flat)
        self.assertTrue(all(value < 0 for value in flat))

    def test_ladder_center_is_zero(self) -> None:
        result = evaluate(perpetuity_assumptions(0.05))
        ladder = {row["shockBp"]: row for row in result["ladder"]}
        self.assertAlmostEqual(ladder[0]["changePct"], 0.0)
        self.assertLess(ladder[25]["changePct"], 0)
        self.assertGreater(ladder[-25]["changePct"], 0)
        # 凸性：+25bp 与 -25bp 的冲击幅度不对称
        self.assertGreater(abs(ladder[-25]["changePct"]), abs(ladder[25]["changePct"]))

    def test_dcf_rows_discount_factors(self) -> None:
        rows = build_from_paths(
            cash_flow=100.0,
            rates=[0.05] * 3,
            growths=[0.0] * 3,
            terminal_growth=0.0,
            risk_premium=0.0,
        )["rows"]
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(rows[0]["discountFactor"], 1 / 1.05, places=8)
        self.assertAlmostEqual(rows[2]["presentValue"], 100 / (1.05 ** 3), places=6)

    def test_custom_cash_flow_schedule(self) -> None:
        assumptions = Assumptions(
            cash_flow=100.0,
            horizon=3,
            cash_flows=(110.0, 121.0, 133.1),
            terminal_growth=0.0,
            risk_premium=0.0,
            base_rate=0.10,
            target_rate=0.10,
            path_shape="static",
        )
        result = evaluate(assumptions)
        expected = 110 / 1.1 + 121 / 1.21 + 133.1 / 1.331 + 133.1 / 0.1 / 1.331
        self.assertAlmostEqual(result["summary"]["value"], expected, delta=0.01)
        self.assertAlmostEqual(result["summary"]["multiple"], expected / 100, delta=0.001)
        self.assertAlmostEqual(result["timeline"][0]["growth"], 0.10, places=6)
        self.assertEqual(result["assumptions"]["cashFlowMode"], "custom")

    def test_custom_flows_from_payload_infer_horizon(self) -> None:
        assumptions = Assumptions.from_payload(
            {
                "cashFlows": [110, 130, 150],
                "cashFlow": 100,
                "baseRate": 0.05,
                "targetRate": 0.05,
                "pathShape": "static",
            }
        )
        self.assertEqual(assumptions.horizon, 3)
        self.assertEqual(assumptions.cash_flows, (110.0, 130.0, 150.0))
        self.assertEqual(assumptions.high_growth_years, 0)

    def test_custom_flows_accept_string_and_reject_invalid(self) -> None:
        assumptions = Assumptions.from_payload({"cashFlows": "110, 120，130"})
        self.assertEqual(assumptions.cash_flows, (110.0, 120.0, 130.0))
        with self.assertRaises(ValidationError):
            Assumptions.from_payload({"cashFlows": [110, -20]})
        with self.assertRaises(ValidationError):
            Assumptions.from_payload({"cashFlows": [110, "abc"]})


if __name__ == "__main__":
    unittest.main()
