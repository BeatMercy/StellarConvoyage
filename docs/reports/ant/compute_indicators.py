"""ANT (Anthropic) 日线指标快照 —— 数据来源：东方财富美股 K 线接口。

用法: python compute_indicators.py [csv路径]
注意：ANT 于 2026-11-19 IPO，样本极短（18 根），长周期指标尚未形成。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def ema(values, n):
    alpha = 2.0 / (n + 1)
    out = []
    prev = values[0]
    for v in values:
        prev = v * alpha + prev * (1 - alpha)
        out.append(prev)
    return out


def ma(values, n):
    out = []
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        out.append(total / n if i >= n - 1 else None)
    return out


def sma_tdx(values, n, m=1):
    """通达信 SMA(X,N,M)：Y=(M*X+(N-M)*Y')/N。"""
    out = []
    prev = None
    for v in values:
        if prev is None:
            prev = v
        else:
            prev = (m * v + (n - m) * prev) / n
        out.append(prev)
    return out


def rsi_wilder(closes, n):
    """标准 Wilder RSI：前 n 个涨跌幅取简单均值作初值，之后递推。

    上市初期样本很短，不用通达信 SMA 的首值播种口径（首根 K 线权重畸高，
    对 18 根样本会把 RSI12 压到 50 以下，失去参考意义）。
    """
    diffs = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    out = [None] * len(closes)
    if len(diffs) < n:
        return out
    gains = [max(d, 0.0) for d in diffs]
    losses = [max(-d, 0.0) for d in diffs]
    avg_gain = sum(gains[:n]) / n
    avg_loss = sum(losses[:n]) / n
    out[n] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    for i in range(n + 1, len(closes)):
        d = diffs[i - 1]
        avg_gain = (avg_gain * (n - 1) + max(d, 0.0)) / n
        avg_loss = (avg_loss * (n - 1) + max(-d, 0.0)) / n
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def main():
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "ant_daily.csv"
    with csv_path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    dates = [r["date"] for r in rows]
    opens = [float(r["open"]) for r in rows]
    highs = [float(r["high"]) for r in rows]
    lows = [float(r["low"]) for r in rows]
    closes = [float(r["close"]) for r in rows]
    volumes = [float(r["volume"]) for r in rows]
    n = len(rows)

    ma5, ma10, ma20, ma24 = ma(closes, 5), ma(closes, 10), ma(closes, 20), ma(closes, 24)
    ema10 = ema(closes, 10)
    base = ema(ema10, 10)  # 短期底部 = EMA(EMA(C,10),10)
    d12 = ema(closes, 12)
    d26 = ema(closes, 26)
    dif = [a - b for a, b in zip(d12, d26)]
    dea = ema(dif, 9)
    macd_hist = [2 * (a - b) for a, b in zip(dif, dea)]

    # KDJ(9,3,3) 通达信口径
    rsv = []
    for i in range(n):
        if i < 8:
            rsv.append(None)
            continue
        lo = min(lows[i - 8 : i + 1])
        hi = max(highs[i - 8 : i + 1])
        rsv.append((closes[i] - lo) / (hi - lo + 1e-4) * 100)
    valid = [r for r in rsv if r is not None]
    k_vals = sma_tdx(valid, 3, 1)
    d_vals = sma_tdx(k_vals, 3, 1)
    k = [None] * 8 + k_vals
    d = [None] * 8 + d_vals
    j = [3 * a - 2 * b if a is not None else None for a, b in zip(k, d)]

    rsi6, rsi12, rsi24 = rsi_wilder(closes, 6), rsi_wilder(closes, 12), rsi_wilder(closes, 24)
    vol_ma5 = ma(volumes, 5)

    def fmt(v, digits=2):
        return None if v is None else round(v, digits)

    rows_out = []
    for i in range(n):
        prev_close = closes[i - 1] if i else None
        rows_out.append(
            {
                "date": dates[i],
                "open": opens[i],
                "high": highs[i],
                "low": lows[i],
                "close": closes[i],
                "volume": volumes[i],
                "changePct": round((closes[i] / prev_close - 1) * 100, 2) if prev_close else round((closes[i] / 83.0 - 1) * 100, 2),
                "ma5": fmt(ma5[i]),
                "ma10": fmt(ma10[i]),
                "ma20": fmt(ma20[i]),
                "ma24": fmt(ma24[i]),
                "base": fmt(base[i]),
                "bbi": None,  # BBI 需 24 根
                "dif": fmt(dif[i], 3),
                "dea": fmt(dea[i], 3),
                "macd": fmt(macd_hist[i], 3),
                "k": fmt(k[i]),
                "d": fmt(d[i]),
                "j": fmt(j[i]),
                "rsi6": fmt(rsi6[i]),
                "rsi12": fmt(rsi12[i]),
                "rsi24": fmt(rsi24[i]),
                "volMa5": round(vol_ma5[i]) if vol_ma5[i] is not None else None,
                "volRatio": round(volumes[i] / vol_ma5[i - 1], 2) if i and vol_ma5[i - 1] else None,
            }
        )

    # BBI(3,6,12,24) 仅在满 24 根后可算
    for i, row in enumerate(rows_out):
        vals = [ma(closes, p)[i] for p in (3, 6, 12, 24)]
        row["bbi"] = round(sum(vals) / 4, 2) if all(v is not None for v in vals) else None

    latest = rows_out[-1]
    prev = rows_out[-2]
    # 区间统计
    hi = max(highs)
    lo = min(lows)
    hi_i, lo_i = highs.index(hi), lows.index(lo)
    summary = {
        "name": "Anthropic",
        "ticker": "ANT (NASDAQ)",
        "bars": n,
        "firstDate": dates[0],
        "lastDate": dates[-1],
        "lastBarNote": "2026-12-15 为盘中数据（美东 10:34 左右），非收盘价",
        "ipoPrice": 83.0,
        "ipoReturnPct": round((closes[-1] / 83.0 - 1) * 100, 2),
        "rangeHigh": hi,
        "rangeHighDate": dates[hi_i],
        "rangeLow": lo,
        "rangeLowDate": dates[lo_i],
        "rangeLowReturnPct": round((closes[-1] / lo - 1) * 100, 2),
        "latest": latest,
        "previous": prev,
        "ma5": fmt(ma5[-1]),
        "ma10": fmt(ma10[-1]),
        "ma20": fmt(ma20[-1]),
        "bbi": rows_out[-1]["bbi"],
        "ema10x2_base": fmt(base[-1]),
        "kdj": {"k": fmt(k[-1]), "d": fmt(d[-1]), "j": fmt(j[-1])},
        "macd": {"dif": fmt(dif[-1], 3), "dea": fmt(dea[-1], 3), "hist": fmt(macd_hist[-1], 3)},
        "rsi": {"rsi6": fmt(rsi6[-1]), "rsi12": fmt(rsi12[-1]), "rsi24": fmt(rsi24[-1])},
        "volume": {"latest": volumes[-1], "volMa5": round(vol_ma5[-1]) if vol_ma5[-1] else None},
        "completed": {
            "date": prev["date"],
            "close": prev["close"],
            "ma5": prev["ma5"],
            "ma10": prev["ma10"],
            "kdj": {"k": prev["k"], "d": prev["d"], "j": prev["j"]},
            "macd": {"dif": prev["dif"], "dea": prev["dea"], "hist": prev["macd"]},
            "rsi": {"rsi6": prev["rsi6"], "rsi12": prev["rsi12"], "rsi24": prev["rsi24"]},
            "volume": {"volMa5": prev["volMa5"], "volRatio": prev["volRatio"]},
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # 指标写入 CSV
    out_csv = HERE / "ant_indicators.csv"
    fields = list(rows_out[-1].keys())
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows_out)
    print(f"\n指标明细已写入 {out_csv}")
    for row in rows_out:
        print(row["date"], "close", row["close"], "ma5", row["ma5"], "ma10", row["ma10"],
              "K", row["k"], "D", row["d"], "J", row["j"], "DIF", row["dif"], "DEA", row["dea"], "MACD", row["macd"],
              "RSI6", row["rsi6"], "RSI12", row["rsi12"])


if __name__ == "__main__":
    main()
