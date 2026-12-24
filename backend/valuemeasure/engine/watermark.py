"""市场水位：象限判定、25bp 敏感度、综合宏观水位指数 MWI。"""

from __future__ import annotations

from ..config import (
    MWI_LEVELS,
    MWI_NORMALIZERS,
    MWI_WEIGHTS,
    ZONES,
    Zone,
)
from ..utils.common import clamp


def zone_for_rate(rate: float) -> Zone:
    """按无风险利率绝对值落入四大水位象限。"""
    for zone in ZONES:
        if zone.upper is not None and rate < zone.upper:
            return zone
    return ZONES[-1]


def zone_payload(zone: Zone, rate: float | None = None) -> dict:
    payload = {
        "id": zone.id,
        "level": zone.level,
        "name": zone.name,
        "shortName": zone.short_name,
        "lower": zone.lower,
        "upper": zone.upper,
        "rangeLabel": zone.range_label,
        "bandLabel": zone.band_label,
        "color": zone.color,
        "tone": zone.tone,
        "description": zone.description,
        "strategy": zone.strategy,
        "lowerPct": zone.lower * 100 if zone.lower is not None else None,
        "upperPct": zone.upper * 100 if zone.upper is not None else None,
    }
    if rate is not None:
        payload["positionPct"] = _zone_position(zone, rate)
    return payload


def _zone_position(zone: Zone, rate: float) -> float | None:
    """当前利率在水位区间内的相对位置（0-1），用于前端刻度指针。"""
    if zone.lower is None and zone.upper is None:
        return None
    if zone.lower is None:
        return clamp(rate / zone.upper, 0, 1) if zone.upper else None
    if zone.upper is None:
        return clamp(1 - 0.5 ** max((rate - zone.lower) / 0.02, 0), 0, 1)
    return clamp((rate - zone.lower) / (zone.upper - zone.lower), 0, 1)


def impact_per_25bp(rate: float) -> float | None:
    """永续模型下 25bp 利率冲击的估值变动百分比。

    ΔV/V ≈ −Δr / r，代入 Δr = 0.25% 得 −0.25 / r（r 以百分点计）。
    该解析式与理论文档中的四档敏感度区间完全对应。
    """
    if rate is None or rate <= 0.0001:
        return None
    return -0.0025 / rate * 100.0


def sensitivity_coefficient(rate: float) -> float | None:
    """边际敏感度系数 S_r = 1 / r（利率以小数计）。"""
    if rate is None or rate <= 0.0001:
        return None
    return 1.0 / rate


def mwi_level(value: float) -> tuple[str, str]:
    for threshold, label, tone in MWI_LEVELS:
        if value < threshold:
            return label, tone
    return MWI_LEVELS[-1][1], MWI_LEVELS[-1][2]


def compute_mwi(rate: float, growth: float, risk_premium: float) -> dict:
    """综合宏观水位指数。

    MWI = ω1·(r/rmax) − ω2·(g/gmax) + ω3·(rp/rpmax)，再线性映射到 0~100。
    高读数 = 高压紧缩水位，低读数 = 低压宽松水位。
    """
    weights = MWI_WEIGHTS
    total_weight = sum(weights.values()) or 1.0
    rate_norm = clamp(rate / MWI_NORMALIZERS["rate_max"], 0.0, 1.0)
    growth_norm = clamp(growth / MWI_NORMALIZERS["growth_max"], -1.0, 1.0)
    risk_norm = clamp(risk_premium / MWI_NORMALIZERS["risk_max"], 0.0, 1.0)

    raw = (
        weights["rate"] * rate_norm
        - weights["growth"] * growth_norm
        + weights["risk"] * risk_norm
    )
    offset = 100.0 * weights["growth"] / total_weight
    value = clamp(100.0 * raw / total_weight + offset, 0.0, 100.0)
    label, tone = mwi_level(value)

    components = [
        {
            "key": "rate",
            "label": "利率压力",
            "value": rate,
            "display": f"{rate * 100:.2f}%",
            "normalized": round(rate_norm, 4),
            "weight": weights["rate"],
            "contribution": round(100.0 * weights["rate"] * rate_norm / total_weight, 2),
            "direction": "pressure",
        },
        {
            "key": "growth",
            "label": "盈利增长支撑",
            "value": growth,
            "display": f"{growth * 100:.1f}%",
            "normalized": round(growth_norm, 4),
            "weight": weights["growth"],
            "contribution": round(-100.0 * weights["growth"] * growth_norm / total_weight, 2),
            "direction": "support",
        },
        {
            "key": "risk",
            "label": "风险溢价压力",
            "value": risk_premium,
            "display": f"{risk_premium * 100:.2f}%",
            "normalized": round(risk_norm, 4),
            "weight": weights["risk"],
            "contribution": round(100.0 * weights["risk"] * risk_norm / total_weight, 2),
            "direction": "pressure",
        },
    ]

    return {
        "value": round(value, 1),
        "level": label,
        "tone": tone,
        "offset": round(offset, 2),
        "inputs": {
            "rate": rate,
            "growth": growth,
            "riskPremium": risk_premium,
        },
        "normalizers": dict(MWI_NORMALIZERS),
        "components": components,
    }


def water_level_table() -> list[dict]:
    return [zone_payload(zone) for zone in ZONES]
