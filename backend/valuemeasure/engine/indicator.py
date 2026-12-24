"""通达信主图指标复刻（V2 打分版）：BBI + KDJ 超跌 + S1/S2/减仓。

对应公式：

    短期底部:EMA(EMA(C,10),10)
    BBI:(MA(C,3)+MA(C,6)+MA(C,12)+MA(C,24))/4
    长期趋势:(MA(C,M1)+MA(C,M2)+MA(C,M3)+MA(C,M4))/4
    RSV:=(C-LLV(L,9))/(HHV(H,9)-LLV(L,9)+0.0001)*100
    K:=SMA(RSV,3,1); D:=SMA(K,3,1); J:=3*K-2*D
    触发条件:J<0 AND REF(J,1)>0
    临界:J>0 AND J<6 AND REF(J,1)>0
    S1（打分）:位置分+放量分+阴幅分+收盘分 >= 7 且 位置分>=1
    S2:S1 后 3~25 日再现 S1，且反抽未过前高 +5%
    减仓:买点后 30 日内 J>=90 或触及短期底部/BBI/长期趋势

这里只做纯计算，不依赖数据库；输入为日线序列，输出逐柱指标与信号。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class IndicatorSettings:
    """与公式参数一一对应，可在 config 中统一调整。"""

    ma_periods: tuple[int, int, int, int] = (10, 20, 60, 120)
    s1_threshold: int = 7
    s2_max_gap: int = 25
    buy_window: int = 30


SIGNAL_META: dict[str, dict] = {
    "s2": {"short": "S2", "label": "S2 二次派发", "tone": "danger", "action": "清仓"},
    "s1": {"short": "S1", "label": "S1 高位放量大阴线", "tone": "danger", "action": "清仓"},
    "reduce": {"short": "减", "label": "减仓信号", "tone": "warning", "action": "减仓"},
    "buy": {"short": "买", "label": "J<0 超跌买点", "tone": "opportunity", "action": "分批买入"},
    "probe": {"short": "临", "label": "临界买点", "tone": "opportunity", "action": "小仓试探"},
    "add": {"short": "超B", "label": "超B 加仓", "tone": "opportunity", "action": "加仓"},
}

SIGNAL_PRIORITY = ("s2", "s1", "reduce", "buy", "probe", "add")


# --------------------------------------------------------------------------- #
# 基础序列函数（与通达信语义对齐）
# --------------------------------------------------------------------------- #
def _ma(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0:
        return out
    total = 0.0
    for index, value in enumerate(values):
        total += value
        if index >= period:
            total -= values[index - period]
        if index >= period - 1:
            out[index] = total / period
    return out


def _ema(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if not values or period <= 0:
        return out
    alpha = 2.0 / (period + 1.0)
    previous = float(values[0])
    out[0] = previous
    for index in range(1, len(values)):
        previous = float(values[index]) * alpha + previous * (1.0 - alpha)
        out[index] = previous
    return out


def _ema_skip_none(values: Sequence[float | None], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    alpha = 2.0 / (period + 1.0)
    previous: float | None = None
    for index, value in enumerate(values):
        if value is None:
            continue
        if previous is None:
            previous = float(value)
        else:
            previous = float(value) * alpha + previous * (1.0 - alpha)
        out[index] = previous
    return out


def _sma_tdx(values: Sequence[float | None], period: int, weight: int) -> list[float | None]:
    """通达信 SMA(X,N,M) = (M*X + (N-M)*Y') / N。"""
    out: list[float | None] = [None] * len(values)
    previous: float | None = None
    for index, value in enumerate(values):
        if value is None:
            continue
        if previous is None:
            previous = float(value)
        else:
            previous = (weight * float(value) + (period - weight) * previous) / period
        out[index] = previous
    return out


def _rolling_max(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for index in range(len(values)):
        if index >= period - 1:
            out[index] = max(values[index - period + 1 : index + 1])
    return out


def _rolling_min(values: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    for index in range(len(values)):
        if index >= period - 1:
            out[index] = min(values[index - period + 1 : index + 1])
    return out


def _barslast(flags: Sequence[bool]) -> list[int]:
    """REF 之前的 BARSLAST：今天成立返回 0；从未成立返回 0（与通达信一致）。"""
    out: list[int] = []
    last = -1
    for index, flag in enumerate(flags):
        if flag:
            last = index
        out.append(0 if last < 0 else index - last)
    return out


def _count(flags: Sequence[bool], end: int, window: int) -> int:
    """COUNT(X, N)：以 end 结尾的 N 根内成立次数；window<=0 返回 0。"""
    if window <= 0 or end < 0:
        return 0
    start = max(0, end - window + 1)
    return sum(1 for index in range(start, end + 1) if flags[index])


def _prev_max(values: Sequence[float], index: int, period: int) -> float | None:
    """REF(HHV(X,N),1)：不含当前柱的 N 日最高。"""
    if index <= 0:
        return None
    start = max(0, index - period)
    window = values[start:index]
    return max(window) if window else None


def _r(value: float | None, digits: int = 3) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


# --------------------------------------------------------------------------- #
# 主计算
# --------------------------------------------------------------------------- #
def analyze(
    bars: Sequence[dict],
    settings: IndicatorSettings | None = None,
    *,
    wide: bool = False,
) -> dict:
    """输入日线序列（date/open/high/low/close/volume），输出指标与信号。

    wide=True 表示 20cm 板块（科创/创业/北交）或港股，阴幅分档会单独放宽。
    """
    conf = settings or IndicatorSettings()
    total = len(bars)
    if total == 0:
        return {
            "bars": [],
            "signals": [],
            "latest": None,
            "settings": _settings_payload(conf),
        }

    dates = [str(bar["date"]) for bar in bars]
    opens = [float(bar["open"]) for bar in bars]
    highs = [float(bar["high"]) for bar in bars]
    lows = [float(bar["low"]) for bar in bars]
    closes = [float(bar["close"]) for bar in bars]
    volumes = [float(bar.get("volume") or 0.0) for bar in bars]

    ma_periods = set((3, 6, 12, 24)) | set(conf.ma_periods)
    ma_cache = {period: _ma(closes, period) for period in ma_periods}

    bbi: list[float | None] = [None] * total
    for index in range(total):
        values = [ma_cache[period][index] for period in (3, 6, 12, 24)]
        if all(value is not None for value in values):
            bbi[index] = sum(values) / 4.0  # type: ignore[arg-type]

    base = _ema_skip_none(_ema(closes, 10), 10)

    trend: list[float | None] = [None] * total
    for index in range(total):
        values = [ma_cache[period][index] for period in conf.ma_periods]
        if all(value is not None for value in values):
            trend[index] = sum(values) / len(values)  # type: ignore[arg-type]

    low9 = _rolling_min(lows, 9)
    high9 = _rolling_max(highs, 9)
    rsv: list[float | None] = [None] * total
    for index in range(total):
        if low9[index] is None or high9[index] is None:
            continue
        span = high9[index] - low9[index] + 0.0001
        rsv[index] = (closes[index] - low9[index]) / span * 100.0  # type: ignore[operator]

    k_line = _sma_tdx(rsv, 3, 1)
    d_line = _sma_tdx(k_line, 3, 1)
    j_line: list[float | None] = [
        (3.0 * k_line[index] - 2.0 * d_line[index])
        if k_line[index] is not None and d_line[index] is not None
        else None
        for index in range(total)
    ]

    # 第一遍：J 相关的基础信号
    trigger = [False] * total
    probe = [False] * total
    for index in range(total):
        current_j = j_line[index]
        previous_j = j_line[index - 1] if index > 0 else None
        if current_j is None or previous_j is None:
            continue
        trigger[index] = current_j < 0 and previous_j > 0
        probe[index] = 0 < current_j < 6 and previous_j > 0

    # 超B：触发条件后首次单日大跌 3% 或累计跌 5%
    single_drop = [False] * total
    cumulative_big = [False] * total
    first_extra = [False] * total
    combined_ok = [False] * total
    barslast_trigger = _barslast(trigger)
    for index in range(total):
        if index == 0:
            continue
        gap = barslast_trigger[index]
        single_drop[index] = trigger[index - 1] and (closes[index] / closes[index - 1] - 1) * 100 <= -3
        anchor = index - gap
        anchor_close = closes[anchor] if 0 <= anchor < total else closes[index]
        drop_since = (anchor_close - closes[index]) / anchor_close * 100 if anchor_close else 0.0
        sum_trigger = _count(trigger, index, gap + 1)
        count_single = _count(single_drop, index, gap)
        cumulative_big[index] = (
            sum_trigger > 0
            and drop_since >= 5
            and not single_drop[index]
            and count_single == 0
        )
        combined_ok[index] = single_drop[index] or cumulative_big[index]
        first_extra[index] = combined_ok[index] and _count(combined_ok, index, gap + 1) == 1

    buy_point = [trigger[index] or first_extra[index] for index in range(total)]
    barslast_buy = _barslast(buy_point)

    # 第二遍：S1 打分 + S2 + 减仓
    position_score: list[int] = [0] * total
    volume_score: list[int] = [0] * total
    body_score: list[int] = [0] * total
    close_score: list[int] = [0] * total
    score_total: list[int] = [0] * total
    s1_flags = [False] * total
    s2_flags = [False] * total
    reduce_flags = [False] * total
    reduce_raw = [False] * total
    volume_ma5 = _ma(volumes, 5)

    body3 = 9 if wide else 6
    body2 = 6 if wide else 4
    body1 = 4 if wide else 3

    for index in range(total):
        current_j = j_line[index]
        current_base = base[index]
        current_bbi = bbi[index]
        previous_close = closes[index - 1] if index > 0 else None
        previous_volume = volumes[index - 1] if index > 0 else None
        if (
            current_j is None
            or current_base is None
            or current_bbi is None
            or previous_close is None
            or previous_close <= 0
        ):
            continue

        start_price = max(previous_close, opens[index])
        deviation_bbi = (start_price - current_bbi) / current_bbi * 100.0
        deviation_base = (start_price - current_base) / current_base * 100.0
        drop_pct = (previous_close - closes[index]) / previous_close * 100.0
        volume_ratio = volumes[index] / (previous_volume + 0.0001) if previous_volume is not None else 0.0

        high30 = _prev_max(highs, index, 30)
        high20 = _prev_max(highs, index, 20)
        high10 = _prev_max(highs, index, 10)

        if (
            deviation_bbi >= 10
            or deviation_base >= 12
            or (high30 is not None and start_price >= high30 * 0.99)
        ):
            pos_score = 3
        elif (
            deviation_bbi >= 6
            or deviation_base >= 8
            or (high20 is not None and start_price >= high20 * 0.95)
        ):
            pos_score = 2
        elif (
            deviation_bbi >= 3
            or deviation_base >= 5
            or (high10 is not None and start_price >= high10 * 0.95)
        ):
            pos_score = 1
        else:
            pos_score = 0

        if volume_ratio >= 2.2:
            vol_score = 3
        elif volume_ratio >= 1.6:
            vol_score = 2
        elif volume_ratio >= 1.3 or (
            volume_ma5[index] is not None and volumes[index] >= volume_ma5[index] * 1.5
        ):
            vol_score = 1
        else:
            vol_score = 0

        if drop_pct >= body3:
            b_score = 3
        elif drop_pct >= body2:
            b_score = 2
        elif drop_pct >= body1:
            b_score = 1
        else:
            b_score = 0

        span = highs[index] - lows[index]
        if span > 0 and closes[index] <= lows[index] + span * 0.45:
            c_score = 2
        elif span > 0 and closes[index] <= lows[index] + span * 0.7:
            c_score = 1
        else:
            c_score = 0

        total_score = pos_score + vol_score + b_score + c_score
        position_score[index] = pos_score
        volume_score[index] = vol_score
        body_score[index] = b_score
        close_score[index] = c_score
        score_total[index] = total_score

        s1_flags[index] = (
            closes[index] < opens[index]
            and drop_pct >= 2.5
            and pos_score >= 1
            and total_score >= conf.s1_threshold
        )

        # 减仓（先记原始条件，后面做去重）
        gap_buy = barslast_buy[index]
        if 1 <= gap_buy <= conf.buy_window:
            j_ready = current_j >= 90
            mean_ready = (
                current_base * 0.99 <= closes[index] <= current_base * 1.04
                and current_j >= 80
            )
            pressure_ready = (
                (current_bbi * 0.99 <= closes[index] <= current_bbi * 1.03)
                or (
                    trend[index] is not None
                    and trend[index] * 0.98 <= closes[index] <= trend[index] * 1.04
                )
            ) and current_j >= 75
            reduce_raw[index] = (j_ready or mean_ready or pressure_ready) and not s1_flags[index]

    # 减仓去重：同一波只标第一根（对应 NOT(REF(减仓初,1)) AND NOT(REF(减仓初,2))）
    for index in range(total):
        if not reduce_raw[index]:
            continue
        if index >= 1 and reduce_raw[index - 1]:
            continue
        if index >= 2 and reduce_raw[index - 2]:
            continue
        reduce_flags[index] = True

    # S2：S1 后 3~25 日再现 S1，且反抽未过第一根 S1 高点 +5%
    barslast_s1 = _barslast(s1_flags)
    for index in range(total):
        if not s1_flags[index] or index == 0:
            continue
        gap = barslast_s1[index - 1] + 1
        had_s1 = _count(s1_flags, index - 1, 60) >= 1
        if not had_s1 or gap < 3 or gap > conf.s2_max_gap:
            continue
        bounce_high = _prev_max(highs, index, gap)
        first_high = highs[index - gap] if index - gap >= 0 else None
        if bounce_high is None or first_high is None:
            continue
        if bounce_high <= first_high * 1.05:
            s2_flags[index] = True

    # 输出
    flags_by_bar: list[dict[str, bool]] = []
    bars_out: list[dict] = []
    for index in range(total):
        flags = {
            "buy": trigger[index],
            "probe": probe[index],
            "add": first_extra[index],
            "reduce": reduce_flags[index],
            "s1": s1_flags[index],
            "s2": s2_flags[index],
        }
        flags_by_bar.append(flags)
        bars_out.append(
            {
                "date": dates[index],
                "open": _r(opens[index]),
                "high": _r(highs[index]),
                "low": _r(lows[index]),
                "close": _r(closes[index]),
                "volume": volumes[index],
                "bbi": _r(bbi[index]),
                "base": _r(base[index]),
                "trend": _r(trend[index]),
                "k": _r(k_line[index], 2),
                "d": _r(d_line[index], 2),
                "j": _r(j_line[index], 2),
                "scores": {
                    "position": position_score[index],
                    "volume": volume_score[index],
                    "body": body_score[index],
                    "close": close_score[index],
                    "total": score_total[index],
                },
                "flags": flags,
            }
        )

    signals: list[dict] = []
    for index in range(total):
        for kind in SIGNAL_PRIORITY:
            if not flags_by_bar[index][kind]:
                continue
            meta = SIGNAL_META[kind]
            signals.append(
                {
                    "date": dates[index],
                    "index": index,
                    "kind": kind,
                    "label": meta["label"],
                    "short": meta["short"],
                    "tone": meta["tone"],
                    "action": meta["action"],
                    "price": bars_out[index]["close"],
                    "close": bars_out[index]["close"],
                    "j": bars_out[index]["j"],
                }
            )
            break

    last = bars_out[-1]
    previous_close = bars_out[-2]["close"] if total > 1 else None
    change = (last["close"] - previous_close) if previous_close else None
    change_pct = (change / previous_close * 100) if previous_close and change is not None else None
    latest = {
        **last,
        "change": _r(change, 2),
        "changePct": _r(change_pct, 2),
        "signals": [signal for signal in signals if signal["date"] == last["date"]],
    }

    return {
        "bars": bars_out,
        "signals": signals,
        "latest": latest,
        "settings": _settings_payload(conf),
    }


def _settings_payload(conf: IndicatorSettings) -> dict:
    return {
        "maPeriods": list(conf.ma_periods),
        "s1Threshold": conf.s1_threshold,
        "s2MaxGap": conf.s2_max_gap,
        "buyWindow": conf.buy_window,
    }


# 板块判定：科创板 / 创业板 / 北交所 / 港股按 20cm 口径处理
_WIDE_PREFIXES = ("68", "30", "4", "8", "9")


def is_wide_board(code: str) -> bool:
    text = str(code or "").strip()
    return len(text) == 6 and text.startswith(_WIDE_PREFIXES)
