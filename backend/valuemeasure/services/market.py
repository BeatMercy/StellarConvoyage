"""市场水位快照服务：把数据、模型与信号合成为大盘所需的单次响应。"""

from __future__ import annotations

from ..config import (
    CORE_SERIES,
    DATA_MODE_LABELS,
    DEFAULT_EPS_GROWTH,
    DEFAULT_RISK_PREMIUM,
    REFERENCE_MODEL,
    SERIES,
    SERIES_BY_ID,
    SHOCK_LADDER,
    SOURCE_LABELS,
    ZONES,
)
from ..db import Database
from ..data import amv
from ..engine import regime as regime_engine
from ..engine import valuation, watermark
from ..data.status import coverage_summary, data_mode, series_status
from ..utils.common import now_iso, today_iso


def _pct(value: float | None) -> float | None:
    return None if value is None else value / 100.0


def _change(history: list[tuple[str, float]], lookback: int) -> float | None:
    if len(history) <= lookback:
        return None
    return history[-1][1] - history[-1 - lookback][1]


def _series_payload(database: Database, series_id: str) -> dict:
    definition = SERIES_BY_ID[series_id]
    history = database.history(series_id)
    latest = database.latest(series_id)
    source = latest["source"] if latest else "none"
    changes = {
        "change1d": _change(history, 1),
        "change5d": _change(history, 5),
        "change20d": _change(history, 20),
        "change60d": _change(history, 60),
        "change250d": _change(history, 250),
    }
    rounded = {key: (round(value, 4) if value is not None else None) for key, value in changes.items()}
    rounded["change20dBp"] = (
        round(changes["change20d"] * 100, 2) if changes["change20d"] is not None else None
    )
    spark = [round(value, 4) for _, value in history[-64:]]
    return {
        "id": series_id,
        "name": definition.name,
        "shortName": definition.short_name,
        "unit": definition.unit,
        "category": definition.category,
        "description": definition.description,
        "value": round(latest["value"], 4) if latest else None,
        "date": latest["date"] if latest else None,
        "source": source,
        "sourceLabel": SOURCE_LABELS.get(source, "未接入"),
        "spark": spark,
        **rounded,
    }


def _value(database: Database, series_id: str, fallback_pct: float) -> tuple[float, dict | None]:
    latest = database.latest(series_id)
    if latest:
        return latest["value"], latest
    return fallback_pct, None


def _term_spread_payload(
    database: Database, rate10_pct: float, rate2_pct: float, rate10_date: str | None
) -> dict:
    latest = database.latest("T10Y2Y")
    if latest:
        value = latest["value"]
        date = latest["date"]
        source = latest["source"]
    else:
        value = round(rate10_pct - rate2_pct, 4)
        date = rate10_date
        source = "derived"
    return {"value": value, "date": date, "source": source, "inverted": value < 0}


def reference_block(rate: float) -> dict:
    assumptions = valuation.reference_assumptions(rate)
    growths = valuation.growth_path(
        assumptions.near_term_growth,
        assumptions.terminal_growth,
        assumptions.high_growth_years,
        assumptions.horizon,
    )
    rates = [rate] * assumptions.horizon
    base = valuation.build_from_paths(
        assumptions.cash_flow,
        rates,
        growths,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )
    up25 = valuation.build_from_paths(
        assumptions.cash_flow,
        valuation.shifted(rates, 25),
        growths,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]
    down25 = valuation.build_from_paths(
        assumptions.cash_flow,
        valuation.shifted(rates, -25),
        growths,
        assumptions.terminal_growth,
        risk_premium=assumptions.risk_premium,
    )["value"]
    duration = -((up25 - down25) / (2 * base["value"] * 0.0025)) if base["value"] else None
    return {
        "assumptions": assumptions.to_dict(),
        "value": base["value"],
        "multiple": base["multiple"],
        "terminalSharePct": (base["terminalShare"] or 0) * 100,
        "duration": duration,
        "impact25UpPct": (up25 / base["value"] - 1) * 100 if base["value"] else None,
        "impact25DownPct": (down25 / base["value"] - 1) * 100 if base["value"] else None,
        "up25": up25,
        "down25": down25,
        "rate": rate,
    }


def _curve(rate: float) -> list[dict]:
    assumptions = valuation.reference_assumptions(rate)
    points = valuation.valuation_curve(assumptions)
    for point in points:
        point["zoneLevel"] = watermark.zone_for_rate(point["rate"]).level
        point["zoneColor"] = watermark.zone_for_rate(point["rate"]).color
    return points


def _ladder(rate: float) -> list[dict]:
    assumptions = valuation.reference_assumptions(rate)
    ladder = valuation.build_ladder(assumptions)
    for item in ladder:
        zone = watermark.zone_for_rate(item["rate"])
        item["zoneLevel"] = zone.level
        item["zoneName"] = zone.short_name
        item["zoneColor"] = zone.color
    return ladder


def water_levels(rate: float) -> list[dict]:
    representatives = {1: 0.0125, 2: 0.0225, 3: 0.0375, 4: 0.0500}
    current = watermark.zone_for_rate(rate)
    rows: list[dict] = []
    for zone in ZONES:
        probe = representatives[zone.level]
        analytic = watermark.impact_per_25bp(probe)
        dcf = reference_block(probe)
        rows.append(
            {
                **watermark.zone_payload(zone),
                "probeRate": probe,
                "impactPct": analytic,
                "dcfImpactPct": dcf["impact25UpPct"],
                "multiple": dcf["multiple"],
                "current": zone.level == current.level,
            }
        )
    return rows


def _advisory(zone: dict, mwi: dict, regime: dict, impact: dict) -> dict:
    severity = regime["severity"]
    if severity >= 4:
        stance, tone, risk_budget = "宏观防御", "danger", "显著降低"
    elif severity == 3:
        stance, tone, risk_budget = "谨慎防御", "warning", "适度降低"
    elif zone["level"] >= 4 and mwi["value"] >= 50:
        stance, tone, risk_budget = "偏防御", "warning", "中性偏低"
    elif mwi["value"] >= 75:
        stance, tone, risk_budget = "偏防御", "warning", "中性偏低"
    elif mwi["value"] <= 35 and zone["level"] <= 2:
        stance, tone, risk_budget = "进攻", "opportunity", "提升"
    else:
        stance, tone, risk_budget = "均衡", "neutral", "中性"

    actions = [zone["strategy"], regime["strategy"]]
    alerts = [regime["alert"]]
    if impact.get("per25bpPct") is not None:
        alerts.append(
            f"当前 {impact['rate'] * 100:.2f}% 利率水平下，25bp 上行对应约 "
            f"{impact['per25bpPct']:.1f}% 的估值冲击。"
        )
    if mwi["value"] >= 80:
        alerts.append("MWI 已进入高压紧缩区间，需压缩高久期敞口。")
    elif mwi["value"] <= 20:
        alerts.append("MWI 处于极低水位，流动性宽松但估值脆弱，警惕预期反转。")

    summary = (
        f"当前处于{zone['shortName']}（{zone['name']}），10Y 利率 "
        f"{impact['rate'] * 100:.2f}%；综合水位 MWI {mwi['value']:.1f}（{mwi['level']}），"
        f"宏观联动状态为「{regime['label']}」。"
    )
    return {
        "stance": stance,
        "tone": tone,
        "riskBudget": risk_budget,
        "summary": summary,
        "actions": actions,
        "alerts": alerts,
    }


def _amv_block(database: Database) -> dict | None:
    history = database.history("AMV")
    if not history:
        return None
    dates = [item[0] for item in history]
    values = [item[1] for item in history]
    latest_date, latest = history[-1]

    def mean_last(count: int) -> float | None:
        window = values[-count:]
        return round(sum(window) / len(window), 2) if window else None

    ma5 = mean_last(5)
    ma20 = mean_last(20)
    ma5_prev = round(sum(values[-10:-5]) / 5, 2) if len(values) >= 10 else None
    change20 = latest - values[-21] if len(values) > 21 else None
    change20_pct = (latest / values[-21] - 1) * 100 if len(values) > 21 and values[-21] else None
    high60 = max(values[-60:])
    low60 = min(values[-60:])
    position = (latest - low60) / (high60 - low60) * 100 if high60 > low60 else None

    if ma5 is not None and ma5_prev is not None and latest > ma5 and ma5 > ma5_prev:
        signal = {
            "code": "inflow",
            "label": "资金流入",
            "tone": "opportunity",
            "description": "0AMV 位于 5 日均线上方且均线抬升，活跃筹码与资金增加。",
        }
    elif ma5 is not None and ma5_prev is not None and latest < ma5 and ma5 < ma5_prev:
        signal = {
            "code": "outflow",
            "label": "资金流出",
            "tone": "warning",
            "description": "0AMV 位于 5 日均线下方且均线走低，活跃资金撤离。",
        }
    else:
        signal = {
            "code": "entangled",
            "label": "趋势纠缠",
            "tone": "neutral",
            "description": "0AMV 与 5 日均线反复纠缠，市场处于方向选择阶段。",
        }

    latest_row = database.latest("AMV")
    source = latest_row["source"] if latest_row else "compass_screenshot"
    return {
        "value": round(latest, 2),
        "date": latest_date,
        "change20d": round(change20, 2) if change20 is not None else None,
        "change20dPct": round(change20_pct, 2) if change20_pct is not None else None,
        "ma5": ma5,
        "ma20": ma20,
        "ma5Prev": ma5_prev,
        "high60": round(high60, 2),
        "low60": round(low60, 2),
        "positionPct": round(position, 1) if position is not None else None,
        "signal": signal,
        "source": source,
        "sourceLabel": SOURCE_LABELS.get(source, source),
        "first": dates[0],
        "last": dates[-1],
        "count": len(history),
    }


def _amv_model_block(database: Database) -> dict | None:
    history = database.history("AMV_MODEL")
    if not history:
        return None
    dates = [item[0] for item in history]
    values = [item[1] for item in history]
    latest_date, latest = history[-1]
    change20 = latest - values[-21] if len(values) > 21 else None
    change20_pct = (latest / values[-21] - 1) * 100 if len(values) > 21 and values[-21] else None
    high60 = max(values[-60:])
    low60 = min(values[-60:])
    position = (latest - low60) / (high60 - low60) * 100 if high60 > low60 else None

    fit = amv.load_fit() or {}
    validation = dict(fit.get("validation") or {})
    screenshot_by_date = dict(database.history("AMV"))
    screenshot_value = screenshot_by_date.get(latest_date)
    screenshot_date = latest_date if screenshot_value is not None else None
    diff_pct = None
    if screenshot_value:
        diff_pct = (latest / screenshot_value - 1) * 100
    if validation.get("scaledMae") and screenshot_value:
        validation["scaledMaePct"] = validation["scaledMae"] / screenshot_value * 100

    return {
        "value": round(latest, 2),
        "date": latest_date,
        "change20d": round(change20, 2) if change20 is not None else None,
        "change20dPct": round(change20_pct, 2) if change20_pct is not None else None,
        "high60": round(high60, 2),
        "low60": round(low60, 2),
        "positionPct": round(position, 1) if position is not None else None,
        "first": dates[0],
        "last": dates[-1],
        "count": len(history),
        "source": "eastmoney_all_a",
        "sourceLabel": SOURCE_LABELS.get("eastmoney_all_a", "eastmoney_all_a"),
        "screenshot": {
            "value": round(screenshot_value, 2) if screenshot_value else None,
            "date": screenshot_date,
            "diffPct": round(diff_pct, 2) if diff_pct is not None else None,
        },
        "validation": validation,
        "train": fit.get("train"),
        "test": fit.get("test"),
        "coefficients": fit.get("coefficients"),
        "features": fit.get("features"),
    }


def build_snapshot(database: Database) -> dict:
    series = {series_id: _series_payload(database, series_id) for series_id in SERIES_BY_ID}
    rate10_pct, rate10_latest = _value(database, "DGS10", 4.25)
    rate30_pct, _ = _value(database, "DGS30", 4.80)
    rate2_pct, _ = _value(database, "DGS2", 4.10)
    effr_pct, _ = _value(database, "EFFR", 3.60)
    hy_pct, hy_latest = _value(database, "HYOAS", DEFAULT_RISK_PREMIUM * 100)
    rate10 = rate10_pct / 100.0

    zone = watermark.zone_for_rate(rate10)
    zone_payload = watermark.zone_payload(zone, rate10)
    impact_pct = watermark.impact_per_25bp(rate10)
    coefficient = watermark.sensitivity_coefficient(rate10)
    reference = reference_block(rate10)

    hy_decimal = hy_pct / 100.0
    mwi = watermark.compute_mwi(rate10, DEFAULT_EPS_GROWTH, hy_decimal)

    dgs10_history = database.history("DGS10")
    rate_change = _change(dgs10_history, 20) or 0.0
    rate_change_bp = rate_change * 100
    eps_history = database.history("EPS_REVISION")
    earnings_change = _change(eps_history, 20) or 0.0
    regime = regime_engine.classify(
        rate_change_bp=rate_change_bp,
        earnings_change=earnings_change,
        rate_value=rate10_pct,
        earnings_value=eps_history[-1][1] if eps_history else None,
    )

    term_spread = _term_spread_payload(
        database,
        rate10_pct,
        rate2_pct,
        rate10_latest["date"] if rate10_latest else None,
    )

    term_structure = [
        {
            "id": "DGS2",
            "label": "2Y",
            "value": rate2_pct,
            "change20d": series["DGS2"]["change20d"],
            "color": "#bcd9ec",
        },
        {
            "id": "DGS10",
            "label": "10Y",
            "value": rate10_pct,
            "change20d": series["DGS10"]["change20d"],
            "color": "#fafdfc",
        },
        {
            "id": "DGS30",
            "label": "30Y",
            "value": rate30_pct,
            "change20d": series["DGS30"]["change20d"],
            "color": "#d5c9e3",
        },
        {
            "id": "EFFR",
            "label": "EFFR",
            "value": effr_pct,
            "change20d": series["EFFR"]["change20d"],
            "color": "#eed49e",
        },
    ]

    as_of_candidates = [
        series[series_id]["date"] for series_id in CORE_SERIES if series.get(series_id, {}).get("date")
    ]
    as_of = max(as_of_candidates) if as_of_candidates else today_iso()

    impact = {
        "rate": rate10,
        "per25bpPct": impact_pct,
        "coefficient": coefficient,
        "referencePer25bpPct": reference["impact25UpPct"],
        "duration": reference["duration"],
        "referenceValue": reference["value"],
        "referenceMultiple": reference["multiple"],
    }

    mode = data_mode(database)
    return {
        "asOf": as_of,
        "generatedAt": now_iso(),
        "dataMode": mode,
        "dataModeLabel": DATA_MODE_LABELS.get(mode, mode),
        "series": series,
        "rates": {
            "DGS10": series["DGS10"],
            "DGS30": series["DGS30"],
            "DGS2": series["DGS2"],
            "EFFR": series["EFFR"],
            "HYOAS": series["HYOAS"],
            "T10Y2Y": series["T10Y2Y"],
            "EPS_REVISION": series["EPS_REVISION"],
            "AMV": series["AMV"],
            "AMV_MODEL": series["AMV_MODEL"],
        },
        "amv": _amv_block(database),
        "amvModel": _amv_model_block(database),
        "termStructure": term_structure,
        "termSpread": term_spread,
        "zone": zone_payload,
        "zones": watermark.water_level_table(),
        "waterLevels": water_levels(rate10),
        "impact": impact,
        "mwi": mwi,
        "regime": regime,
        "advisory": _advisory(zone_payload, mwi, regime, impact),
        "reference": reference,
        "curve": _curve(rate10),
        "ladder": _ladder(rate10),
        "shockLadder": list(SHOCK_LADDER),
        "referenceModel": dict(REFERENCE_MODEL),
        "dataStatus": {
            "series": series_status(database),
            "coverage": coverage_summary(database),
            "hyPremiumAssumed": hy_latest is None,
        },
        "sync": _sync_block(database),
    }


def _sync_block(database: Database) -> dict:
    latest = database.latest_sync_run()
    import json

    detail = None
    if latest and latest.get("detail"):
        try:
            detail = json.loads(latest["detail"])
        except (TypeError, json.JSONDecodeError):
            detail = None
    return {
        "lastSyncAt": database.get_meta("last_sync_at"),
        "lastRun": {
            "id": latest["id"],
            "status": latest["status"],
            "startedAt": latest["started_at"],
            "finishedAt": latest["finished_at"],
            "message": latest["message"],
            "points": latest["points"],
            "trigger": latest["trigger"],
            "detail": detail,
        }
        if latest
        else None,
    }

def build_defaults(database: Database) -> dict:
    latest = database.latest("DGS10")
    rate10 = (latest["value"] / 100.0) if latest else 0.0425
    assumptions = valuation.Assumptions(
        base_rate=rate10,
        target_rate=max(rate10 - 0.01, 0.001),
        path_shape="linear",
        **{
            "cash_flow": REFERENCE_MODEL["cashFlow"],
            "horizon": REFERENCE_MODEL["horizon"],
            "near_term_growth": REFERENCE_MODEL["nearTermGrowth"],
            "high_growth_years": REFERENCE_MODEL["highGrowthYears"],
            "terminal_growth": REFERENCE_MODEL["terminalGrowth"],
            "risk_premium": REFERENCE_MODEL["riskPremium"],
        },
    )
    return {
        "assumptions": assumptions.to_dict(),
        "presets": valuation.get_presets(),
        "pathShapes": [
            {"id": key, "label": label} for key, label in valuation.PATH_SHAPE_LABELS.items()
        ],
        "zones": watermark.water_level_table(),
        "marketRate": rate10,
        "referenceModel": dict(REFERENCE_MODEL),
        "shockLadder": list(SHOCK_LADDER),
        "defaults": {
            "epsGrowth": DEFAULT_EPS_GROWTH,
            "riskPremium": DEFAULT_RISK_PREMIUM,
        },
    }
