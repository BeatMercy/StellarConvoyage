"""从指南针 0AMV 日 K 截图反推 OHLC（研究脚本）。

坐标轴：274000 / 245800 / 217600 / 189400 / 161200
K 线：211 根，x 中心 71..2595.5；日期取自已验证的收盘序列。
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
IMAGE = Path(r"C:\Users\a3049\.dsh-beta\attachments\v1\objects\08\087bd933428ce90992712e907673ba4c91f4c412ae88622855cd2c07d72c97aa")
CLOSE_CSV = ROOT / "backend/valuemeasure/data/amv_digitized.csv"
OUT = ROOT / "backend/valuemeasure/data/amv_digitized_ohlc.csv"


def main() -> None:
    im = Image.open(IMAGE).convert("RGB")
    a = np.array(im)
    r = a[:, :, 0].astype(int)
    g = a[:, :, 1].astype(int)
    b = a[:, :, 2].astype(int)
    red = (r > 200) & (g < 110) & (b < 110) & (r > g + 80)
    green = (g > 150) & (r > 40) & (b > 40) & (g > r + 50) & (g > b + 50)
    mask = (red | green)[40:810, :]

    ys = np.array([45, 199, 352, 507, 660], dtype=float)
    vals = np.array([274000, 245800, 217600, 189400, 161200], dtype=float)
    coef = np.polyfit(ys, vals, 1)

    def value_at(y: float) -> float:
        return float(np.polyval(coef, y))

    with CLOSE_CSV.open("r", encoding="utf-8") as handle:
        dates = [row["date"] for row in csv.DictReader(handle)]
    if len(dates) != 211:
        raise RuntimeError(f"日期数不是 211: {len(dates)}")

    centers = np.linspace(71.0, 2595.5, 211)
    bars = []
    for index, center in enumerate(centers):
        cx = int(round(center))
        body = mask[:, max(0, cx - 5) : cx + 6]
        counts = body.sum(axis=1)
        rows = np.where(counts >= 5)[0]
        if len(rows) == 0:
            rows = np.where(counts >= 2)[0]
        if len(rows) == 0:
            rows = np.where(counts > 0)[0]
        top = int(rows.min()) + 40
        bottom = int(rows.max()) + 40
        wick = mask[:, max(0, cx - 1) : cx + 2]
        wick_rows = np.where(wick.sum(axis=1) > 0)[0]
        if len(wick_rows) == 0:
            wick_rows = rows
        high = int(wick_rows.min()) + 40
        low = int(wick_rows.max()) + 40

        seg = a[top : bottom + 1, max(0, cx - 5) : cx + 6].reshape(-1, 3).astype(int)
        reds = ((seg[:, 0] > 180) & (seg[:, 0] > seg[:, 1] + 60)).sum()
        greens = ((seg[:, 1] > 140) & (seg[:, 1] > seg[:, 0] + 40)).sum()
        is_red = reds >= greens
        open_ = value_at(bottom) if is_red else value_at(top)
        close = value_at(top) if is_red else value_at(bottom)
        high_v = max(value_at(high), open_, close)
        low_v = min(value_at(low), open_, close)
        bars.append(
            {
                "date": dates[index],
                "open": round(open_, 2),
                "high": round(high_v, 2),
                "low": round(low_v, 2),
                "close": round(close, 2),
            }
        )

    with OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "open", "high", "low", "close"])
        writer.writeheader()
        writer.writerows(bars)

    with CLOSE_CSV.open("r", encoding="utf-8") as handle:
        old = {row["date"]: float(row["close"]) for row in csv.DictReader(handle)}
    errors = [abs(bar["close"] - old[bar["date"]]) / old[bar["date"]] * 100 for bar in bars]
    print(f"rows={len(bars)} close MAE={sum(errors) / len(errors):.3f}% max={max(errors):.3f}%")
    print(bars[0], bars[-1])


if __name__ == "__main__":
    main()
