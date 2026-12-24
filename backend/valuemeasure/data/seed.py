"""离线演示数据生成器。

当数据库为空（或数据源不可达）时，用带有真实市场形态的确定性序列兜底，
保证系统在完全离线的环境下依旧可演示：利率周期、倒挂、信用利差脉冲等。

注意：seed 序列在 UI 与 API 中均标记为「离线演示数据」，
一旦真实数据同步成功即被覆盖（VMS_PURGE_SEED=true 时）。
"""

from __future__ import annotations

import bisect
import math
import random
from datetime import date, timedelta

from ..config import SEED_START_DATE
from ..utils.common import business_days, clamp, parse_iso, today_iso

# 10 年期美债收益率锚点（%，形态贴近 2018-2026 的实际周期）
_DGS10_ANCHORS: list[tuple[str, float]] = [
    ("2018-01-02", 2.46),
    ("2018-11-08", 3.24),
    ("2019-09-03", 1.47),
    ("2020-03-09", 0.54),
    ("2020-08-04", 0.52),
    ("2021-01-04", 0.93),
    ("2021-03-31", 1.74),
    ("2021-12-31", 1.51),
    ("2022-06-14", 3.48),
    ("2022-10-24", 4.25),
    ("2023-03-02", 3.92),
    ("2023-07-06", 4.05),
    ("2023-10-19", 4.98),
    ("2024-04-25", 4.70),
    ("2024-09-16", 3.62),
    ("2024-12-31", 4.57),
    ("2025-05-15", 4.45),
    ("2025-10-15", 4.05),
    ("2026-04-15", 4.35),
    ("2026-09-15", 4.85),
    ("2026-11-04", 4.95),
]

# 30Y − 10Y 期限溢价（百分点）
_SPREAD30_ANCHORS: list[tuple[str, float]] = [
    ("2018-01-02", 0.28),
    ("2019-09-03", 0.50),
    ("2020-08-04", 0.90),
    ("2021-12-31", 0.50),
    ("2022-10-24", 0.10),
    ("2023-10-19", 0.10),
    ("2024-09-16", 0.30),
    ("2025-05-15", 0.45),
    ("2026-09-15", 0.50),
    ("2026-11-04", 0.37),
]

# 10Y − 2Y 期限利差（百分点，负值代表倒挂）
_SPREAD2_ANCHORS: list[tuple[str, float]] = [
    ("2018-01-02", 0.50),
    ("2019-09-03", 0.07),
    ("2020-08-04", 0.48),
    ("2021-12-31", 0.79),
    ("2022-10-24", -0.42),
    ("2023-07-06", -0.95),
    ("2024-04-25", -0.30),
    ("2024-09-16", 0.06),
    ("2025-05-15", 0.25),
    ("2026-09-15", 0.30),
    ("2026-11-04", 0.34),
]

# 联邦基金有效利率（%），阶梯式变动
_EFFR_ANCHORS: list[tuple[str, float]] = [
    ("2018-01-02", 1.42),
    ("2018-12-20", 2.40),
    ("2019-08-01", 2.13),
    ("2019-10-31", 1.55),
    ("2020-03-16", 0.08),
    ("2021-12-31", 0.08),
    ("2022-03-17", 0.33),
    ("2022-06-16", 1.21),
    ("2022-09-22", 3.08),
    ("2022-12-15", 4.10),
    ("2023-03-23", 4.83),
    ("2023-07-27", 5.33),
    ("2024-09-19", 4.83),
    ("2024-11-08", 4.58),
    ("2024-12-19", 4.33),
    ("2025-06-19", 4.08),
    ("2025-10-30", 3.83),
    ("2026-06-18", 3.58),
    ("2026-11-04", 3.58),
]

# 高收益债 OAS（%）
_HYOAS_ANCHORS: list[tuple[str, float]] = [
    ("2018-01-02", 3.60),
    ("2018-12-20", 5.30),
    ("2020-03-23", 10.90),
    ("2020-12-31", 3.80),
    ("2021-12-31", 3.10),
    ("2022-10-24", 5.60),
    ("2023-03-20", 5.30),
    ("2023-12-29", 3.20),
    ("2024-08-05", 4.10),
    ("2025-04-08", 4.60),
    ("2026-11-04", 3.60),
]


def _dated(anchors: list[tuple[str, float]]) -> list[tuple[date, float]]:
    return [(date.fromisoformat(day), value) for day, value in anchors]


def _interpolate(anchors: list[tuple[date, float]], day: date) -> float:
    if day <= anchors[0][0]:
        return anchors[0][1]
    if day >= anchors[-1][0]:
        return anchors[-1][1]
    keys = [item[0] for item in anchors]
    index = bisect.bisect_right(keys, day) - 1
    x0, y0 = anchors[index]
    x1, y1 = anchors[index + 1]
    span = (x1 - x0).days or 1
    weight = (day - x0).days / span
    return y0 + (y1 - y0) * weight


def _step(anchors: list[tuple[date, float]], day: date) -> float:
    value = anchors[0][1]
    for anchor_day, anchor_value in anchors:
        if anchor_day <= day:
            value = anchor_value
        else:
            break
    return value


def generate_all(
    start: str = SEED_START_DATE, end: str | None = None
) -> dict[str, list[tuple[str, float]]]:
    end_date = parse_iso(end or today_iso())
    start_date = parse_iso(start)
    if start_date > end_date:
        start_date = end_date - timedelta(days=365)

    days = business_days(start_date, end_date)
    rng = random.Random(20261105)

    dgs10_anchors = _dated(_DGS10_ANCHORS)
    spread30_anchors = _dated(_SPREAD30_ANCHORS)
    spread2_anchors = _dated(_SPREAD2_ANCHORS)
    effr_anchors = _dated(_EFFR_ANCHORS)
    hy_anchors = _dated(_HYOAS_ANCHORS)

    series: dict[str, list[tuple[str, float]]] = {
        key: [] for key in ("DGS10", "DGS30", "DGS2", "EFFR", "T10Y2Y", "HYOAS", "EPS_REVISION")
    }

    noise10 = 0.0
    noise_hy = 0.0
    noise_eps = 0.0

    for index, day in enumerate(days):
        noise10 = 0.88 * noise10 + rng.gauss(0.0, 0.012)
        noise_hy = 0.90 * noise_hy + rng.gauss(0.0, 0.05)
        noise_eps = 0.93 * noise_eps + rng.gauss(0.0, 0.10)

        iso = day.isoformat()
        dgs10 = clamp(_interpolate(dgs10_anchors, day) + noise10, 0.30, 8.0)
        spread30 = clamp(_interpolate(spread30_anchors, day) + rng.gauss(0.0, 0.01), 0.02, 1.20)
        spread2 = clamp(_interpolate(spread2_anchors, day) + rng.gauss(0.0, 0.01), -1.10, 1.60)

        dgs30 = dgs10 + spread30
        dgs2 = max(dgs10 - spread2, 0.05)
        effr = _step(effr_anchors, day)
        hy = clamp(_interpolate(hy_anchors, day) + noise_hy, 2.40, 12.0)
        eps_cycle = (
            2.0 * math.sin(2 * math.pi * index / 520.0)
            + 0.9 * math.sin(2 * math.pi * index / 190.0)
            + 0.4 * math.sin(2 * math.pi * index / 61.0)
        )
        eps_revision = clamp(eps_cycle + noise_eps, -3.5, 3.5)

        series["DGS10"].append((iso, round(dgs10, 3)))
        series["DGS30"].append((iso, round(dgs30, 3)))
        series["DGS2"].append((iso, round(dgs2, 3)))
        series["EFFR"].append((iso, round(effr, 3)))
        series["T10Y2Y"].append((iso, round(dgs10 - dgs2, 3)))
        series["HYOAS"].append((iso, round(hy, 3)))
        series["EPS_REVISION"].append((iso, round(eps_revision, 3)))

    return series


def generate_series(series_id: str, start: str = SEED_START_DATE) -> list[tuple[str, float]]:
    return generate_all(start=start).get(series_id, [])
