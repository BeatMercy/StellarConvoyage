"""估值计算引擎。

核心模型
--------
1. 显式预测期自由现金流折现（DCF）：
       V = Σ CF_t / Π(1 + y_t)^t  +  TV_N / Π(1 + y_N)^N
       TV_N = CF_N × (1 + g) / (y_N − g)
   其中 y_t = 无风险利率路径 r_t + 风险溢价 spread。

2. 永续年金（戈登增长）解析解：
       V = CF_1 / (r + spread − g)
   用于曲线、热力图与理论校验。

3. 利率冲击：对整条利率路径做平行移动（默认 ±25bp），
   采用中心差分计算有效久期与凸性，确保与理论中的非线性敏感度一致。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..config import REFERENCE_MODEL, SHOCK_LADDER
from ..utils.common import clamp
from ..utils.errors import ValidationError

PATH_SHAPES = ("linear", "immediate", "static")
PATH_SHAPE_LABELS = {
    "linear": "线性路径（逐年定价）",
    "immediate": "一次性重定价（首年到位）",
    "static": "利率锁定（无路径变化）",
}


def _pick(payload: dict, *keys: str, default=None):
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return default


def _number(
    payload: dict,
    keys: tuple[str, ...],
    default: float,
    label: str,
    low: float,
    high: float,
) -> float:
    raw = _pick(payload, *keys, default=None)
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValidationError(f"{label}必须为数字")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label}必须为数字") from exc
    if not math.isfinite(value):
        raise ValidationError(f"{label}必须为有限数字")
    if value < low or value > high:
        raise ValidationError(
            f"{label}超出合理区间（{low} ~ {high}）",
            details={"field": keys[0], "value": value},
        )
    return value


def _integer(
    payload: dict,
    keys: tuple[str, ...],
    default: int,
    label: str,
    low: int,
    high: int,
) -> int:
    raw = _pick(payload, *keys, default=None)
    if raw is None:
        return default
    try:
        value = int(float(raw))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label}必须为整数") from exc
    if value < low or value > high:
        raise ValidationError(f"{label}需在 {low} ~ {high} 之间")
    return value


def _cash_flows(payload: dict) -> tuple[float, ...] | None:
    """解析自定义现金流序列（CF₁…CF_N）。支持数组或逗号 / 空格分隔字符串。"""
    raw = _pick(payload, "cashFlows", "cash_flows", default=None)
    if raw is None:
        return None
    if isinstance(raw, str):
        cleaned = raw.replace("，", " ").replace(",", " ").replace(";", " ").replace("；", " ")
        raw = [part for part in cleaned.split() if part]
    if not isinstance(raw, (list, tuple)):
        raise ValidationError("自定义现金流必须为数组，例如 [110, 121, 133.1]")
    if not 1 <= len(raw) <= 40:
        raise ValidationError("自定义现金流年数需在 1 ~ 40 年之间")
    values: list[float] = []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, bool):
            raise ValidationError(f"第 {index} 年现金流必须为数字")
        try:
            value = float(item)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"第 {index} 年现金流必须为数字") from exc
        if not math.isfinite(value) or value <= 0 or value > 1e9:
            raise ValidationError(f"第 {index} 年现金流需为 0 ~ 1e9 之间的正数")
        values.append(round(value, 6))
    return tuple(values)


@dataclass
class Assumptions:
    cash_flow: float = 100.0
    horizon: int = 10
    near_term_growth: float = 0.08
    high_growth_years: int = 5
    terminal_growth: float = 0.03
    risk_premium: float = 0.035
    base_rate: float = 0.0425
    target_rate: float = 0.0325
    path_shape: str = "linear"
    cash_flows: tuple[float, ...] | None = None

    # ------------------------------------------------------------------ #
    @classmethod
    def from_payload(cls, payload: dict | None) -> "Assumptions":
        payload = payload or {}
        base_rate = _number(
            payload, ("baseRate", "base_rate"), 0.0425, "起始无风险利率", -0.02, 0.30
        )
        target_rate = _number(
            payload, ("targetRate", "target_rate"), base_rate - 0.01, "目标无风险利率", -0.02, 0.30
        )
        shape = str(_pick(payload, "pathShape", "path_shape", default="linear")).strip().lower()
        if shape not in PATH_SHAPES:
            raise ValidationError(
                "利率路径形态仅支持 linear / immediate / static",
                details={"field": "pathShape", "value": shape},
            )
        custom_flows = _cash_flows(payload)
        horizon = len(custom_flows) if custom_flows else _integer(
            payload, ("horizon", "years"), 10, "预测期", 1, 40
        )
        high_growth_years = 0 if custom_flows else _integer(
            payload, ("highGrowthYears", "high_growth_years"), 5, "高增长年数", 0, 40
        )
        return cls(
            cash_flow=_number(
                payload, ("cashFlow", "cash_flow"), 100.0, "当期现金流", 0.01, 1e9
            ),
            horizon=horizon,
            near_term_growth=_number(
                payload, ("nearTermGrowth", "near_term_growth"), 0.08, "近端增速", -0.90, 0.60
            ),
            high_growth_years=high_growth_years,
            terminal_growth=_number(
                payload, ("terminalGrowth", "terminal_growth"), 0.03, "永续增长率", -0.10, 0.12
            ),
            risk_premium=_number(
                payload, ("riskPremium", "risk_premium"), 0.035, "风险溢价", 0.0, 0.30
            ),
            base_rate=base_rate,
            target_rate=target_rate,
            path_shape=shape,
            cash_flows=custom_flows,
        )

    def validate(self) -> "Assumptions":
        if self.cash_flows and len(self.cash_flows) != self.horizon:
            raise ValidationError("自定义现金流的长度必须与预测期一致")
        if not self.cash_flows and self.high_growth_years > self.horizon:
            raise ValidationError("高增长年数不能超过预测期")
        min_discount = min(self.base_rate, self.target_rate) + self.risk_premium
        if min_discount - self.terminal_growth <= 0.002:
            raise ValidationError(
                "永续增长率必须显著低于最低贴现率（无风险利率 + 风险溢价）",
                details={
                    "minDiscount": round(min_discount, 6),
                    "terminalGrowth": self.terminal_growth,
                },
            )
        return self

    def to_dict(self) -> dict:
        return {
            "cashFlow": self.cash_flow,
            "horizon": self.horizon,
            "nearTermGrowth": self.near_term_growth,
            "highGrowthYears": self.high_growth_years,
            "terminalGrowth": self.terminal_growth,
            "riskPremium": self.risk_premium,
            "baseRate": self.base_rate,
            "targetRate": self.target_rate,
            "pathShape": self.path_shape,
            "pathShapeLabel": PATH_SHAPE_LABELS.get(self.path_shape, self.path_shape),
            "cashFlows": list(self.cash_flows) if self.cash_flows else None,
            "cashFlowMode": "custom" if self.cash_flows else "growth",
        }


# ---------------------------------------------------------------------- #
# 路径构造
# ---------------------------------------------------------------------- #
def rate_path(base_rate: float, target_rate: float, shape: str, horizon: int) -> list[float]:
    if shape == "static":
        return [base_rate] * horizon
    if shape == "immediate":
        return [target_rate] * horizon
    return [base_rate + (target_rate - base_rate) * t / horizon for t in range(1, horizon + 1)]


def growth_path(
    near_term: float, terminal: float, high_years: int, horizon: int
) -> list[float]:
    """近端高增长 → 线性衰减至永续增长。"""
    path: list[float] = []
    remaining = max(horizon - high_years, 1)
    for year in range(1, horizon + 1):
        if year <= high_years:
            path.append(near_term)
        else:
            weight = (year - high_years) / remaining
            weight = clamp(weight, 0.0, 1.0)
            path.append(near_term + (terminal - near_term) * weight)
    return path


def shifted(rates: list[float], shift_bp: float) -> list[float]:
    delta = shift_bp / 10000.0
    return [rate + delta for rate in rates]


def cash_flow_schedule(assumptions: Assumptions) -> tuple[list[float], list[float]]:
    """返回 (CF₁…CF_N, 对应增速序列)。

    自定义现金流模式直接使用输入序列，并从序列反推增速用于展示；
    增长模式则按近端高增长 → 永续增长衰减生成。
    """
    if assumptions.cash_flows:
        flows = [float(item) for item in assumptions.cash_flows]
        growths: list[float] = []
        previous = assumptions.cash_flow
        for flow in flows:
            growths.append(flow / previous - 1.0 if previous else 0.0)
            previous = flow
        return flows, growths

    growths = growth_path(
        assumptions.near_term_growth,
        assumptions.terminal_growth,
        assumptions.high_growth_years,
        assumptions.horizon,
    )
    flows = []
    cash = assumptions.cash_flow
    for growth in growths:
        cash *= 1.0 + growth
        flows.append(cash)
    return flows, growths


# ---------------------------------------------------------------------- #
# 单次估值
# ---------------------------------------------------------------------- #
def build_from_schedule(
    cash_flows: list[float],
    growths: list[float],
    rates: list[float],
    terminal_growth: float,
    *,
    risk_premium: float,
) -> dict:
    """按显式现金流、增长序列与折现率路径估值（rates 为无风险利率）。"""
    if not (len(cash_flows) == len(growths) == len(rates)):
        raise ValidationError("现金流、增长率与利率路径的长度必须一致")
    rows: list[dict] = []
    discount_factor = 1.0
    pv_explicit = 0.0
    for year, (cash, growth, risk_free) in enumerate(
        zip(cash_flows, growths, rates), start=1
    ):
        discount_rate = risk_free + risk_premium
        if discount_rate <= -0.99:
            raise ValidationError("贴现率异常，无法估值")
        discount_factor /= 1.0 + discount_rate
        present_value = cash * discount_factor
        pv_explicit += present_value
        rows.append(
            {
                "year": year,
                "riskFreeRate": risk_free,
                "discountRate": discount_rate,
                "growth": growth,
                "cashFlow": cash,
                "discountFactor": discount_factor,
                "presentValue": present_value,
            }
        )

    terminal_discount = rates[-1] + risk_premium
    spread = terminal_discount - terminal_growth
    if spread <= 0.001:
        raise ValidationError(
            "终端贴现率必须高于永续增长率",
            details={
                "terminalDiscountRate": round(terminal_discount, 6),
                "terminalGrowth": terminal_growth,
            },
        )
    terminal_cash = cash_flows[-1] * (1.0 + terminal_growth)
    terminal_value = terminal_cash / spread
    terminal_pv = terminal_value * discount_factor
    total = pv_explicit + terminal_pv
    return {
        "rows": rows,
        "value": total,
        "pvExplicit": pv_explicit,
        "terminalValue": terminal_value,
        "terminalPv": terminal_pv,
        "terminalShare": terminal_pv / total if total else None,
        "finalCashFlow": cash_flows[-1],
        "terminalDiscountRate": terminal_discount,
        "multiple": None,
        "earningsYield": None,
    }


def build_from_paths(
    cash_flow: float,
    rates: list[float],
    growths: list[float],
    terminal_growth: float,
    *,
    risk_premium: float,
) -> dict:
    """增长模型入口：由 CF₀ 与增长路径生成现金流后估值。"""
    flows: list[float] = []
    cash = cash_flow
    for growth in growths:
        cash *= 1.0 + growth
        flows.append(cash)
    result = build_from_schedule(flows, growths, rates, terminal_growth, risk_premium=risk_premium)
    result["multiple"] = result["value"] / cash_flow if cash_flow else None
    result["earningsYield"] = cash_flow / result["value"] if result["value"] else None
    return result


def value_for_static_rate(
    assumptions: Assumptions,
    rate: float,
    *,
    shock_bp: float = 0.0,
) -> float:
    cash_flows, growths = cash_flow_schedule(assumptions)
    rates = [rate + shock_bp / 10000.0] * assumptions.horizon
    return build_from_schedule(
        cash_flows,
        growths,
        rates,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]


# ---------------------------------------------------------------------- #
# 完整评估
# ---------------------------------------------------------------------- #
def evaluate(
    assumptions: Assumptions,
    *,
    compare_target_rate: float | None = None,
    shock_bp: float = 25.0,
) -> dict:
    assumptions.validate()
    cash_flows, growths = cash_flow_schedule(assumptions)
    base_rates = rate_path(
        assumptions.base_rate, assumptions.target_rate, assumptions.path_shape, assumptions.horizon
    )
    base = build_from_schedule(
        cash_flows,
        growths,
        base_rates,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )

    if compare_target_rate is None:
        compare_target_rate = assumptions.target_rate - 0.01
    compare_target_rate = float(compare_target_rate)
    if not (-0.02 <= compare_target_rate <= 0.30):
        raise ValidationError("对比情景目标利率超出合理区间（-2% ~ 30%）")

    compare_rates = rate_path(
        assumptions.base_rate, compare_target_rate, assumptions.path_shape, assumptions.horizon
    )
    compare = build_from_schedule(
        cash_flows,
        growths,
        compare_rates,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )

    # 平行冲击与有效久期
    shock_bp = clamp(float(shock_bp), -500.0, 500.0)
    value_up = build_from_schedule(
        cash_flows,
        growths,
        shifted(base_rates, abs(shock_bp)),
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]
    value_down = build_from_schedule(
        cash_flows,
        growths,
        shifted(base_rates, -abs(shock_bp)),
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]

    value_up25 = build_from_schedule(
        cash_flows,
        growths,
        shifted(base_rates, 25),
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]
    value_down25 = build_from_schedule(
        cash_flows,
        growths,
        shifted(base_rates, -25),
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]

    base_value = base["value"]
    duration = -(value_up25 - value_down25) / (2 * base_value * 0.0025) if base_value else None
    convexity = (
        (value_up25 + value_down25 - 2 * base_value) / (base_value * 0.0025 ** 2)
        if base_value
        else None
    )

    curve = valuation_curve(assumptions)
    heatmap = sensitivity_heatmap(assumptions)

    return {
        "assumptions": assumptions.to_dict(),
        "summary": {
            "value": base_value,
            "multiple": base_value / assumptions.cash_flow if assumptions.cash_flow else None,
            "earningsYieldPct": (assumptions.cash_flow / base_value * 100) if base_value else 0,
            "pvExplicit": base["pvExplicit"],
            "terminalValue": base["terminalValue"],
            "terminalPv": base["terminalPv"],
            "terminalSharePct": (base["terminalShare"] or 0) * 100,
            "duration": duration,
            "convexity": convexity,
            "impact25UpPct": (value_up25 / base_value - 1) * 100 if base_value else None,
            "impact25DownPct": (value_down25 / base_value - 1) * 100 if base_value else None,
            "shockBp": abs(shock_bp),
            "shockUpPct": (value_up / base_value - 1) * 100 if base_value else None,
            "shockDownPct": (value_down / base_value - 1) * 100 if base_value else None,
            "shockUpValue": value_up,
            "shockDownValue": value_down,
        },
        "timeline": base["rows"],
        "comparison": {
            "targetRate": compare_target_rate,
            "value": compare["value"],
            "deltaPct": (compare["value"] / base_value - 1) * 100 if base_value else None,
            "timeline": compare["rows"],
        },
        "curve": curve,
        "heatmap": heatmap,
        "ladder": build_ladder(assumptions),
    }


def build_ladder(assumptions: Assumptions) -> list[dict]:
    """以当前目标利率水平为基准的 ±bp 平行冲击阶梯。"""
    cash_flows, growths = cash_flow_schedule(assumptions)
    anchor = assumptions.target_rate
    base_rates = [anchor] * assumptions.horizon
    base_value = build_from_schedule(
        cash_flows,
        growths,
        base_rates,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]
    results = []
    for shock in SHOCK_LADDER:
        value = build_from_schedule(
            cash_flows,
            growths,
            shifted(base_rates, shock),
            assumptions.terminal_growth,
            risk_premium=assumptions.risk_premium,
        )["value"]
        results.append(
            {
                "shockBp": shock,
                "rate": anchor + shock / 10000.0,
                "value": value,
                "changePct": (value / base_value - 1) * 100 if base_value else None,
            }
        )
    return results


def valuation_curve(
    assumptions: Assumptions,
    *,
    low: float = 0.005,
    high: float = 0.085,
    step: float = 0.0025,
) -> list[dict]:
    """估值随无风险利率变化的曲线（利率锁定，不含路径预期）。"""
    points: list[dict] = []
    rate = low
    while rate <= high + 1e-9:
        try:
            value = value_for_static_rate(assumptions, rate)
            points.append(
                {
                    "rate": rate,
                    "value": value,
                    "multiple": value / assumptions.cash_flow if assumptions.cash_flow else None,
                }
            )
        except ValidationError:
            points.append({"rate": rate, "value": None, "multiple": None})
        rate += step
    return points


def sensitivity_heatmap(
    assumptions: Assumptions,
    *,
    rate_low: float = 0.005,
    rate_high: float = 0.085,
    rate_step: float = 0.0025,
    growth_low: float = -0.01,
    growth_high: float = 0.08,
    growth_step: float = 0.005,
    shock_bp: float = 25.0,
) -> dict:
    """利率 × 永续增长率 的 25bp 冲击灵敏度矩阵（%）。"""
    rates: list[float] = []
    rate = rate_low
    while rate <= rate_high + 1e-9:
        rates.append(rate)
        rate += rate_step
    growths: list[float] = []
    growth = growth_low
    while growth <= growth_high + 1e-9:
        growths.append(growth)
        growth += growth_step

    matrix: list[list[float | None]] = []
    for g in growths:
        row: list[float | None] = []
        for r in rates:
            probe = Assumptions(
                cash_flow=assumptions.cash_flow,
                horizon=assumptions.horizon,
                near_term_growth=assumptions.near_term_growth,
                high_growth_years=assumptions.high_growth_years,
                terminal_growth=g,
                risk_premium=assumptions.risk_premium,
                base_rate=r,
                target_rate=r,
                path_shape="static",
                cash_flows=assumptions.cash_flows,
            )
            try:
                v0 = value_for_static_rate(probe, r)
                v1 = value_for_static_rate(probe, r, shock_bp=shock_bp)
                value = (v1 / v0 - 1) * 100 if v0 else None
            except ValidationError:
                value = None
            row.append(round(value, 3) if value is not None else None)
        matrix.append(row)
    return {
        "rates": [round(r, 6) for r in rates],
        "growths": [round(g, 6) for g in growths],
        "values": matrix,
        "metric": "impact25bpPct",
        "unit": "%",
        "shockBp": shock_bp,
    }


# ---------------------------------------------------------------------- #
# 参考模型与预设
# ---------------------------------------------------------------------- #
def reference_assumptions(rate: float) -> Assumptions:
    return Assumptions(
        cash_flow=REFERENCE_MODEL["cashFlow"],
        horizon=REFERENCE_MODEL["horizon"],
        near_term_growth=REFERENCE_MODEL["nearTermGrowth"],
        high_growth_years=REFERENCE_MODEL["highGrowthYears"],
        terminal_growth=REFERENCE_MODEL["terminalGrowth"],
        risk_premium=REFERENCE_MODEL["riskPremium"],
        base_rate=rate,
        target_rate=rate,
        path_shape="static",
    )


PRESETS: tuple[dict, ...] = (
    {
        "id": "growth",
        "name": "高久期成长",
        "tag": "AI / SaaS",
        "description": "现金流集中在远期，终端价值占比高，对利率最敏感。",
        "assumptions": {
            "cashFlow": 100.0,
            "horizon": 10,
            "nearTermGrowth": 0.22,
            "highGrowthYears": 6,
            "terminalGrowth": 0.035,
            "riskPremium": 0.030,
        },
    },
    {
        "id": "quality",
        "name": "均衡蓝筹",
        "tag": "核心资产",
        "description": "中速增长、现金流稳定，久期处于市场中枢。",
        "assumptions": {
            "cashFlow": 100.0,
            "horizon": 10,
            "nearTermGrowth": 0.10,
            "highGrowthYears": 5,
            "terminalGrowth": 0.030,
            "riskPremium": 0.035,
        },
    },
    {
        "id": "cyclical",
        "name": "周期价值",
        "tag": "工业 / 资源",
        "description": "短久期、高折价，估值对利率相对不敏感。",
        "assumptions": {
            "cashFlow": 100.0,
            "horizon": 8,
            "nearTermGrowth": 0.05,
            "highGrowthYears": 3,
            "terminalGrowth": 0.020,
            "riskPremium": 0.055,
        },
    },
    {
        "id": "dividend",
        "name": "高股息公用",
        "tag": "类债券资产",
        "description": "低增长、高分红，估值更多由股息率与无风险利率之差决定。",
        "assumptions": {
            "cashFlow": 100.0,
            "horizon": 10,
            "nearTermGrowth": 0.03,
            "highGrowthYears": 5,
            "terminalGrowth": 0.025,
            "riskPremium": 0.040,
        },
    },
)


def get_presets() -> list[dict]:
    return [
        {
            "id": preset["id"],
            "name": preset["name"],
            "tag": preset["tag"],
            "description": preset["description"],
            "assumptions": dict(preset["assumptions"]),
        }
        for preset in PRESETS
    ]
