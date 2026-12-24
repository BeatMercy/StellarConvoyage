"""0AMV 因子模型研究脚本（公开东财数据，先跑样本）。

模型：
    ln(close) = b0 + b1*z(log 250日成交记忆) + b2*z(log 120日) + b3*z(log 90日)
                + b4*z(log 流通市值) + b5*z(log 自由流通市值) + b6*z(log 当日成交)
再用 close_hat = exp(...) 还原。

数据：
  * 股票列表：东财 push2 clist，按总市值取前 N 只
  * 日线：东财 push2his kline，fqt=0（不复权），含换手率
  * 股本：东财 F10 RPT_F10_EH_EQUITY，含 UNLIMITED_SHARES / FREELIQCI_SHARES

注意：这是研究脚本，样本为当前市值靠前的股票，存在幸存者偏差；
结果不进入线上运行时，也不构成投资建议。
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CACHE = Path(__file__).resolve().parent / "cache"
OUT = Path(__file__).resolve().parent / "amv_factor_fit.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def fetch_json(url: str, referer: str = "https://quote.eastmoney.com/") -> dict:
    request = urllib.request.Request(url, headers={**HEADERS, "Referer": referer})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def market_suffix(code: str) -> tuple[str, str]:
    if code.startswith(("6", "68")):
        return "1", "SH"
    if code.startswith(("0", "3")):
        return "0", "SZ"
    return "0", "BJ"


def stock_list(limit: int) -> list[dict]:
    url = (
        "https://push2.eastmoney.com/api/qt/clist/get?"
        "pn=1&pz=%d&po=1&np=1&fltt=2&invt=2&fid=f20"
        "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
        "&fields=f12,f14,f20,f21,f26" % max(limit, 1)
    )
    payload = fetch_json(url)
    rows = payload.get("data", {}).get("diff") or []
    result = []
    for row in rows[:limit]:
        code = str(row.get("f12", ""))
        if not code:
            continue
        result.append(
            {
                "code": code,
                "name": row.get("f14", ""),
                "total_cap": row.get("f20"),
                "float_cap": row.get("f21"),
                "list_date": str(row.get("f26", "")),
            }
        )
    return result


def get_kline(code: str, start: str = "20090101", end: str = "20261116") -> list[dict]:
    market, _ = market_suffix(code)
    secid = f"{market}.{code}"
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
        f"secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        f"&klt=101&fqt=0&beg={start}&end={end}&lmt=1000000"
    )
    payload = fetch_json(url)
    rows = []
    for line in payload.get("data", {}).get("klines") or []:
        parts = line.split(",")
        if len(parts) < 11:
            continue
        try:
            rows.append(
                {
                    "date": parts[0],
                    "open": float(parts[1]),
                    "close": float(parts[2]),
                    "high": float(parts[3]),
                    "low": float(parts[4]),
                    "volume": float(parts[5]),
                    "amount": float(parts[6]),
                    "turnover": float(parts[10]),
                }
            )
        except ValueError:
            continue
    return rows


def get_equity(code: str) -> list[dict]:
    _, suffix = market_suffix(code)
    secu = f"{code}.{suffix}"
    query = urllib.parse.urlencode(
        {
            "reportName": "RPT_F10_EH_EQUITY",
            "columns": "ALL",
            "filter": f'(SECUCODE="{secu}")',
            "pageNumber": 1,
            "pageSize": 500,
            "sortTypes": 1,
            "sortColumns": "END_DATE",
        }
    )
    url = f"https://datacenter.eastmoney.com/securities/api/data/v1/get?{query}"
    payload = fetch_json(url, referer="https://emweb.securities.eastmoney.com/")
    rows = []
    for row in payload.get("result", {}).get("data") or []:
        day = str(row.get("END_DATE") or "")[:10]
        if not day:
            continue
        try:
            rows.append(
                {
                    "date": day,
                    "total": float(row.get("TOTAL_SHARES") or 0),
                    "float": float(row.get("UNLIMITED_SHARES") or 0),
                    "free": float(row.get("FREELIQCI_SHARES") or row.get("FREE_SHARES") or 0),
                }
            )
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda item: item["date"])
    return rows


def load_stock(code: str, name: str) -> dict | None:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{code}.json"
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("kline") and cached.get("equity"):
                return cached
        except Exception:
            pass
    try:
        kline = get_kline(code)
        equity = get_equity(code)
    except Exception as exc:
        print(f"  ! {code} {name}: {exc}")
        return None
    if not kline or not equity:
        return None
    data = {"code": code, "name": name, "kline": kline, "equity": equity}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def shares_at(equity: list[dict], day: str) -> tuple[float, float] | None:
    current = None
    for row in equity:
        if row["date"] <= day:
            current = row
        else:
            break
    if current is None:
        current = equity[0]
    float_shares = current.get("float") or 0
    free_shares = current.get("free") or float_shares
    if float_shares <= 0:
        return None
    return float_shares, free_shares


def build_rows(stock: dict) -> list[dict]:
    rows = []
    kline = stock["kline"]
    equity = stock["equity"]
    for index, bar in enumerate(kline):
        if bar["close"] <= 0 or bar["turnover"] <= 0:
            continue
        shares = shares_at(equity, bar["date"])
        if not shares:
            continue
        float_shares, free_shares = shares
        if index < 250:
            continue
        window250 = kline[index - 249 : index + 1]
        window120 = kline[index - 119 : index + 1]
        window90 = kline[index - 89 : index + 1]
        if any(item["turnover"] <= 0 for item in window250):
            continue
        mem250 = statistics.mean(item["turnover"] for item in window250)
        mem120 = statistics.mean(item["turnover"] for item in window120)
        mem90 = statistics.mean(item["turnover"] for item in window90)
        rows.append(
            {
                "code": stock["code"],
                "date": bar["date"],
                "close": bar["close"],
                "turnover": bar["turnover"],
                "float_mv": bar["close"] * float_shares / 1e8,
                "free_mv": bar["close"] * free_shares / 1e8,
                "mem250": mem250,
                "mem120": mem120,
                "mem90": mem90,
            }
        )
    return rows


def fit_ols(rows: list[dict]) -> dict:
    features = [
        ("mem250", "log 250日成交记忆"),
        ("mem120", "log 120日成交记忆"),
        ("mem90", "log 90日成交记忆"),
        ("float_mv", "log 流通市值"),
        ("free_mv", "log 自由流通市值"),
        ("turnover", "log 当日成交"),
    ]
    train = [row for row in rows if "2010-01-01" <= row["date"] <= "2023-12-31"]
    test = [row for row in rows if "2024-01-01" <= row["date"] <= "2026-11-16"]
    if len(train) < 100:
        raise RuntimeError("训练样本不足")

    def raw(row: dict) -> list[float]:
        values = []
        for key, _ in features:
            value = row[key]
            if value <= 0:
                value = 1e-6
            values.append(math.log(value))
        return values

    means = []
    stds = []
    for index in range(len(features)):
        column = [raw(row)[index] for row in train]
        means.append(statistics.mean(column))
        std = statistics.pstdev(column)
        stds.append(std if std > 1e-12 else 1.0)

    def design(row: dict) -> list[float]:
        values = raw(row)
        return [1.0] + [(value - means[i]) / stds[i] for i, value in enumerate(values)]

    def target(row: dict) -> float:
        return math.log(row["close"])

    n = 1 + len(features)
    xtx = [[0.0] * n for _ in range(n)]
    xty = [0.0] * n
    for row in train:
        x = design(row)
        y = target(row)
        for i in range(n):
            xty[i] += x[i] * y
            for j in range(n):
                xtx[i][j] += x[i] * x[j]

    # tiny ridge for numerical stability
    for i in range(n):
        xtx[i][i] += 1e-10
    coefficients = solve(xtx, xty)

    def predict(row: dict) -> float:
        x = design(row)
        return sum(coefficients[i] * x[i] for i in range(n))

    def metrics(data: list[dict]) -> dict:
        errors = []
        sq = 0.0
        total = 0.0
        mean_y = statistics.mean(target(row) for row in data)
        for row in data:
            pred = predict(row)
            actual = target(row)
            sq += (pred - actual) ** 2
            total += (actual - mean_y) ** 2
            estimate = math.exp(pred)
            errors.append(abs(estimate - row["close"]) / row["close"] * 100)
        return {
            "n": len(data),
            "r2": 1 - sq / total if total else None,
            "maePct": statistics.mean(errors),
            "medianAePct": statistics.median(errors),
        }

    return {
        "features": [{"key": key, "label": label} for key, label in features],
        "means": dict(zip([key for key, _ in features], means)),
        "stds": dict(zip([key for key, _ in features], stds)),
        "coefficients": {
            "intercept": coefficients[0],
            **{features[i][0]: coefficients[i + 1] for i in range(len(features))},
        },
        "train": metrics(train),
        "test": metrics(test) if test else None,
        "rows": len(rows),
        "trainRows": len(train),
        "testRows": len(test),
    }


def solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    n = len(vector)
    a = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-14:
            raise RuntimeError("矩阵奇异")
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        for j in range(col, n + 1):
            a[col][j] /= divisor
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if abs(factor) < 1e-18:
                continue
            for j in range(col, n + 1):
                a[r][j] -= factor * a[col][j]
    return [a[i][n] for i in range(n)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=80, help="股票数量（按总市值）")
    parser.add_argument("--sleep", type=float, default=0.08)
    args = parser.parse_args()

    started = time.time()
    stocks = stock_list(args.limit)
    print(f"universe: {len(stocks)} / top {args.limit} by total cap")
    rows = []
    used = 0
    for index, stock in enumerate(stocks, 1):
        print(f"[{index}/{len(stocks)}] {stock['code']} {stock['name']}")
        data = load_stock(stock["code"], stock["name"])
        if not data:
            continue
        stock_rows = build_rows(data)
        if len(stock_rows) < 300:
            continue
        rows.extend(stock_rows)
        used += 1
        time.sleep(args.sleep)

    if not rows:
        raise SystemExit("没有可用样本")
    print(f"stocks used={used}, rows={len(rows)}")
    result = fit_ols(rows)
    result.update(
        {
            "generatedAt": datetime.now().isoformat(timespec="seconds"),
            "universe": {
                "requested": args.limit,
                "used": used,
                "source": "eastmoney push2 clist + push2his + RPT_F10_EH_EQUITY",
                "start": "2010-01-01",
                "end": "2023-12-31",
                "outOfSample": "2024-01-01~2026-11-16",
                "note": "按当前总市值取前 N 只，存在幸存者偏差；自由流通股本用 FREELIQCI_SHARES。",
            },
            "elapsedSeconds": round(time.time() - started, 1),
        }
    )
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"saved {OUT}")


if __name__ == "__main__":
    main()
