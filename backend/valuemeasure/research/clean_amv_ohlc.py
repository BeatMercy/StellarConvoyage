"""重新计算 0AMV 截图期 K 线的影线，并写回 SQLite。

背景：截图逐像素反推 OHLC 时，影线扫描会吃到相邻 K 线或均线像素，
出现 10%~20% 的假上下影线。这里复用 `amv.clean_ohlc` 的口径
（单侧影线 ≤ 实体 15% + 价格 0.1%），只重写截图期那 211 根，
每日同步的真实 K 线保持不动。

用法：python backend/valuemeasure/research/clean_amv_ohlc.py
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from valuemeasure import config  # noqa: E402
from valuemeasure.data import amv  # noqa: E402
from valuemeasure.db import Database  # noqa: E402


def _stats(rows: list[dict]) -> tuple[float, float, float, float]:
    values = sorted((row["high"] - row["low"]) / row["close"] * 100 for row in rows if row["close"])
    if not values:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        round(statistics.median(values), 2),
        round(values[int(len(values) * 0.9)], 2),
        round(values[int(len(values) * 0.99)], 2),
        round(max(values), 2),
    )


def main() -> None:
    rows = amv.load_ohlc("screenshot")
    dates = {row[0] for row in rows}

    db = Database(config.DB_PATH)
    db.init()
    before = [row for row in db.candles("AMV") if row["date"] in dates]

    db.upsert_candles("AMV", rows, "compass_screenshot")

    after = [row for row in db.candles("AMV") if row["date"] in dates]
    print(f"rebuilt {len(rows)} screenshot bars ({min(dates)} ~ {max(dates)})")
    print("range p50/p90/p99/max  before:", _stats(before))
    print("range p50/p90/p99/max  after :", _stats(after))
    for day in ("2026-01-06", "2026-02-02", "2026-09-28"):
        old = next((row for row in before if row["date"] == day), None)
        new = next((row for row in after if row["date"] == day), None)
        if old and new:
            print(
                f"{day}  {old['high']:.1f}/{old['low']:.1f} -> {new['high']:.1f}/{new['low']:.1f}"
            )


if __name__ == "__main__":
    main()
