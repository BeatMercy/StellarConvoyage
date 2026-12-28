"""买入区间锚定的分时做 T 价格预测。

做 T V2.5 指标回答的是「分时自己的下一个极值在哪」；本模块把买卖计划里的
「下一次买入区间」当成价格锚，回答做 T 必答的三件事：

  1. 买在哪 —— 区间上沿 / 区间下沿 / 加仓深水价，三档触发价
  2. 等得到吗 —— 今日剩余交易时间内触及各档的概率与预计时点
  3. 赚多少 —— 以触发档为买价、区间宽度推卖价，扣掉双边费用后的净空间

模型只依赖分时本身与计划里的价格，不含任何未来信息；
整日算完再按重播进度切片，与逐点推进结果一致。
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Optional

# A 股连续竞价：09:30-11:30 / 13:00-15:00，合计 240 分钟
SESSION_MINUTES = 240
MORNING_OPEN = 9 * 60 + 30
MORNING_CLOSE = 11 * 60 + 30
AFTERNOON_OPEN = 13 * 60
AFTERNOON_CLOSE = 15 * 60

DEFAULT_PARAMS: dict[str, Any] = {
    # 双边费用及滑点（万分）
    "feeBp": 20,
    # 分钟波动率窗口
    "sigmaWindow": 20,
    # 回归压力：偏离上沿多少算满格
    "pullDev": 0.03,
    # 回归压力：低于分时均价多少算满格
    "pullAvg": 0.01,
    # 回归压力：近窗涨跌幅多少算满格
    "pullSlope": 0.01,
    # 回归压力三因子权重
    "pullWeightDev": 0.45,
    "pullWeightAvg": 0.30,
    "pullWeightSlope": 0.25,
    # 80% 可达走廊的分位
    "bandZ": 0.84,
    # 卖价 = 区间上沿 + 区间宽度 * (base + (1 - base) * 回归压力)
    "sellBase": 0.5,
    # 卖出锚是否受当日可达走廊上沿约束
    "sellBandCap": True,
}


def _number(value: Any) -> Optional[float]:
    if value is None or value is True or value is False:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    try:
        numeric = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _norm_cdf(x: float) -> float:
    """标准正态累积分布。"""
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def _touch_probability(distance: float, sigma: float, minutes: float) -> float:
    """布朗桥：在剩余 minutes 分钟内触到 distance 距离的概率。

    P(touch) = 2 * (1 - Φ(d / (σ * √τ)))，即当前价两侧对称。
    """
    if minutes <= 0 or sigma <= 0 or distance <= 0:
        return 0.0
    z = abs(distance) / (sigma * math.sqrt(minutes))
    return _clamp(2.0 * (1.0 - _norm_cdf(z)))


def _eta_minutes(distance: float, sigma: float) -> Optional[float]:
    """随机游走走完 distance 距离的扩散时间尺度（分钟）。

    这是扩散尺度而非严格期望（无漂移随机游走的首次到达期望是无穷），
    但与上面的触及概率同源，可以直接对照着读。
    """
    if sigma <= 0 or distance <= 0:
        return None
    return (abs(distance) / sigma) ** 2


def _elapsed_minutes(time_text: Any) -> Optional[int]:
    """把 HH:MM 换算成当日已走的交易分钟数（跳过午休）。"""
    if not time_text:
        return None
    text = str(time_text).strip()
    if len(text) < 4:
        return None
    try:
        hour = int(text[0:2])
        minute = int(text[3:5])
    except ValueError:
        return None
    stamp = hour * 60 + minute
    if stamp <= MORNING_OPEN:
        return 0
    if stamp <= MORNING_CLOSE:
        return stamp - MORNING_OPEN
    if stamp < AFTERNOON_OPEN:
        return MORNING_CLOSE - MORNING_OPEN
    if stamp <= AFTERNOON_CLOSE:
        return MORNING_CLOSE - MORNING_OPEN + (stamp - AFTERNOON_OPEN)
    return SESSION_MINUTES


def _remaining_minutes(time_text: Any) -> float:
    elapsed = _elapsed_minutes(time_text)
    if elapsed is None:
        return float(SESSION_MINUTES)
    return float(max(0, SESSION_MINUTES - elapsed))


def _normalize_plan(plan: Optional[dict]) -> dict:
    source = plan or {}
    levels = {
        "buyHigh": _number(source.get("buyHigh")),
        "buyLow": _number(source.get("buyLow")),
        "addPrice": _number(source.get("addPrice")),
        "target1": _number(source.get("target1")),
        "target2": _number(source.get("target2")),
        "stop": _number(source.get("stop")),
    }
    # 只填了一个边界时，把它同时当作上沿与下沿
    if levels["buyHigh"] is None and levels["buyLow"] is not None:
        levels["buyHigh"] = levels["buyLow"]
    if levels["buyLow"] is None and levels["buyHigh"] is not None:
        levels["buyLow"] = levels["buyHigh"]
    # 上下沿写反时纠正
    if (
        levels["buyHigh"] is not None
        and levels["buyLow"] is not None
        and levels["buyLow"] > levels["buyHigh"]
    ):
        levels["buyHigh"], levels["buyLow"] = levels["buyLow"], levels["buyHigh"]
    levels["positionPct"] = _number(source.get("positionPct"))
    levels["cost"] = _number(source.get("cost"))
    return levels


def _empty(plan: dict, params: dict, reason: str) -> dict:
    return {
        "n": 0,
        "reason": reason,
        "plan": plan,
        "params": params,
        "series": {},
        "summary": None,
    }


def compute_zone_forecast(
    bars: Optional[Iterable[dict]],
    plan: Optional[dict],
    params: Optional[dict] = None,
) -> dict:
    """按买入区间锚定，给出逐分钟的做 T 价格预测。

    :param bars: 一分钟分时序列，字段 time / close / avg（high / low 可选）
    :param plan: 买卖计划，字段 buyHigh / buyLow / addPrice / target1 / stop
    :param params: 覆盖默认参数
    :return: 逐点序列与汇总
    """
    merged = dict(DEFAULT_PARAMS)
    merged.update(params or {})
    levels = _normalize_plan(plan)
    rows = [row for row in (bars or []) if isinstance(row, dict)]
    if not rows:
        return _empty(levels, merged, "没有分时数据")
    if levels["buyHigh"] is None or levels["buyLow"] is None:
        return _empty(levels, merged, "该标的还没有设定买入区间，无法锚定预测")

    n = len(rows)
    closes: list[Optional[float]] = [_number(row.get("close")) for row in rows]
    avgs: list[Optional[float]] = [_number(row.get("avg")) for row in rows]
    times = [str(row.get("time") or "") for row in rows]

    upper = levels["buyHigh"]
    lower = levels["buyLow"]
    width = max(upper - lower, 0.0)
    add_price = levels["addPrice"]
    target1 = levels["target1"]
    stop = levels["stop"]

    window = max(2, int(merged["sigmaWindow"]))
    fee_bp = float(merged["feeBp"])
    band_z = float(merged["bandZ"])
    sell_base = float(merged["sellBase"])

    # 分钟绝对变动序列，用于波动率
    changes: list[float] = [0.0]
    for i in range(1, n):
        prev = closes[i - 1]
        cur = closes[i]
        changes.append(abs(cur - prev) if cur is not None and prev is not None else 0.0)

    phase: list[str] = []
    dist_top: list[Optional[float]] = []
    pull: list[float] = []
    sigma: list[float] = []
    band_upper: list[Optional[float]] = []
    band_lower: list[Optional[float]] = []
    reach_high: list[float] = []
    reach_low: list[float] = []
    reach_add: list[Optional[float]] = []
    eta_high: list[Optional[float]] = []
    eta_low: list[Optional[float]] = []
    eta_add: list[Optional[float]] = []
    t_buy: list[Optional[float]] = []
    t_sell: list[Optional[float]] = []
    net_bp: list[Optional[float]] = []
    invalid: list[bool] = []
    rows_out: list[dict] = []

    # 各档首次触及时点
    first_touch: dict[str, Optional[int]] = {"buyHigh": None, "buyLow": None, "addPrice": None}
    touched_upto: dict[str, list[bool]] = {"buyHigh": [], "buyLow": [], "addPrice": []}

    for i in range(n):
        close = closes[i]
        if close is None or close <= 0:
            phase.append("unknown")
            dist_top.append(None)
            pull.append(0.0)
            sigma.append(0.0)
            band_upper.append(None)
            band_lower.append(None)
            reach_high.append(0.0)
            reach_low.append(0.0)
            reach_add.append(None)
            eta_high.append(None)
            eta_low.append(None)
            eta_add.append(None)
            t_buy.append(None)
            t_sell.append(None)
            net_bp.append(None)
            invalid.append(False)
            for key in touched_upto:
                touched_upto[key].append(False)
            rows_out.append({"index": i, "time": times[i], "close": None})
            continue

        # 分钟波动率：近窗平均绝对变动，不足时用已有点数
        start = max(0, i - window + 1)
        sample = changes[start : i + 1]
        sigma_i = sum(sample) / len(sample) if sample else 0.0
        # 单边噪音地板：低于一个最小跳动时视为无波动
        sigma_i = max(sigma_i, 0.0)

        remaining = _remaining_minutes(times[i])

        # 状态与偏离
        if close > upper:
            state = "above"
        elif close >= lower:
            state = "in"
        else:
            state = "below"
        dist_i = (close - upper) / upper * 100.0 if upper else None

        # 回归压力：离区间上沿越远、越弱于均价、动能越弱，压力越大
        dev = max(0.0, (close - upper) / upper) if upper else 0.0
        avg = avgs[i]
        below_avg = 0.0
        if avg is not None and avg > 0:
            below_avg = max(0.0, (avg - close) / avg)
        ref_index = max(0, i - window)
        ref_close = closes[ref_index]
        slope = 0.0
        if ref_close:
            slope = (close - ref_close) / ref_close
        weak = max(0.0, -slope)
        pull_i = _clamp(
            merged["pullWeightDev"] * _clamp(dev / max(merged["pullDev"], 1e-9))
            + merged["pullWeightAvg"] * _clamp(below_avg / max(merged["pullAvg"], 1e-9))
            + merged["pullWeightSlope"] * _clamp(weak / max(merged["pullSlope"], 1e-9))
        )
        if state != "above":
            # 已在区间内或已跌穿，不再谈"回归到上沿"
            pull_i = pull_i * 0.5

        # 今日可达走廊（80%）
        reach_span = band_z * sigma_i * math.sqrt(max(remaining, 0.0))
        band_up = close + reach_span
        band_low = close - reach_span

        # 各档触及概率与预计时点
        def _prob(level: Optional[float]) -> tuple[float, Optional[float]]:
            if level is None:
                return 0.0, None
            gap = abs(level - close)
            prob = _touch_probability(gap, sigma_i, remaining)
            eta = _eta_minutes(gap, sigma_i)
            return prob, eta

        prob_high, eta_h = _prob(upper)
        prob_low, eta_l = _prob(lower)
        prob_add, eta_a = (None, None) if add_price is None else _prob(add_price)

        # 首次触达
        for key, level in (
            ("buyHigh", upper),
            ("buyLow", lower),
            ("addPrice", add_price),
        ):
            hit = False
            if level is not None:
                if key == "buyHigh":
                    hit = close <= level
                elif key == "buyLow":
                    hit = close <= level
                else:
                    hit = close <= level
                if hit and first_touch[key] is None:
                    first_touch[key] = i
            touched_upto[key].append(hit or (first_touch[key] is not None and i >= first_touch[key]))

        # 做 T 决策价：买价锚定买入区间，卖价从区间宽度推
        if state == "above":
            buy_anchor = upper
        elif state == "in":
            buy_anchor = close
        else:
            buy_anchor = add_price if add_price is not None else lower
        sell_anchor = upper + width * (sell_base + (1.0 - sell_base) * pull_i)
        if target1 is not None and target1 > buy_anchor:
            sell_anchor = min(sell_anchor, target1)
        if merged["sellBandCap"] and reach_span > 0:
            sell_anchor = min(sell_anchor, band_up)
        sell_anchor = max(sell_anchor, buy_anchor)
        net_i = (sell_anchor - buy_anchor) / buy_anchor * 10000.0 - fee_bp if buy_anchor else None

        invalid_i = bool(stop is not None and close < stop)

        phase.append(state)
        dist_top.append(dist_i)
        pull.append(pull_i)
        sigma.append(sigma_i)
        band_upper.append(band_up)
        band_lower.append(band_low)
        reach_high.append(prob_high)
        reach_low.append(prob_low)
        reach_add.append(prob_add)
        eta_high.append(eta_h)
        eta_low.append(eta_l)
        eta_add.append(eta_a)
        t_buy.append(buy_anchor)
        t_sell.append(sell_anchor)
        net_bp.append(net_i)
        invalid.append(invalid_i)

        rows_out.append(
            {
                "index": i,
                "time": times[i],
                "close": round(close, 4),
                "phase": state,
                "distTopPct": round(dist_i, 3) if dist_i is not None else None,
                "pull": round(pull_i, 4),
                "sigma": round(sigma_i, 4),
                "bandUpper": round(band_up, 4),
                "bandLower": round(band_low, 4),
                "reachHigh": round(prob_high, 4),
                "reachLow": round(prob_low, 4),
                "reachAdd": round(prob_add, 4) if prob_add is not None else None,
                "etaHigh": round(eta_h, 1) if eta_h is not None else None,
                "etaLow": round(eta_l, 1) if eta_l is not None else None,
                "etaAdd": round(eta_a, 1) if eta_a is not None else None,
                "tBuy": round(buy_anchor, 3),
                "tSell": round(sell_anchor, 3),
                "netBp": round(net_i, 1) if net_i is not None else None,
                "invalid": invalid_i,
            }
        )

    series = {
        "close": closes,
        "phase": phase,
        "distTop": dist_top,
        "pull": pull,
        "sigma": sigma,
        "bandUpper": band_upper,
        "bandLower": band_lower,
        "reachHigh": reach_high,
        "reachLow": reach_low,
        "reachAdd": reach_add,
        "etaHigh": eta_high,
        "etaLow": eta_low,
        "etaAdd": eta_add,
        "tBuy": t_buy,
        "tSell": t_sell,
        "netBp": net_bp,
        "invalid": invalid,
        "touchedHigh": touched_upto["buyHigh"],
        "touchedLow": touched_upto["buyLow"],
        "touchedAdd": touched_upto["addPrice"],
    }

    def _summary_at(index: int) -> dict:
        if index < 0 or index >= len(rows_out):
            return {}
        row = dict(rows_out[index])
        row["firstTouch"] = {key: first_touch[key] for key in first_touch}
        row["levels"] = [
            {
                "key": key,
                "price": level,
                "distPct": round((level - closes[index]) / closes[index] * 100.0, 2)
                if level is not None and closes[index]
                else None,
                "reach": row["reachHigh"] if key == "buyHigh" else (row["reachLow"] if key == "buyLow" else row["reachAdd"]),
                "eta": row["etaHigh"] if key == "buyHigh" else (row["etaLow"] if key == "buyLow" else row["etaAdd"]),
                "firstTouch": first_touch[key],
                "firstTouchTime": times[first_touch[key]] if first_touch[key] is not None else None,
            }
            for key, level in (
                ("buyHigh", upper),
                ("buyLow", lower),
                ("addPrice", add_price),
            )
            if level is not None
        ]
        return row

    return {
        "n": n,
        "reason": None,
        "plan": levels,
        "params": merged,
        "series": series,
        "rows": rows_out,
        "firstTouch": first_touch,
        "summary": _summary_at(n - 1),
    }
