"""全 A 股 0AMV 生成与市场级因子拟合（公开东财数据）。

步骤：
  1. 拉取全部沪深 A 股列表（东财 clist，分页）
  2. 逐股拉取 2009 至今不复权日线 + F10 股本历史
  3. 按活跃筹码池公式生成逐日 0AMV：
        q = volume × 100 / float_shares
        f_t = q + λ(1-q) f_{t-1}, λ=0.9235
        0AMV_t = Σ close_i,t × float_shares_i,t × f_i,t / 1e8
  4. 同时聚合全市场流通市值、自由流通市值、成交额
  5. 拟合市场级模型：
        ln(0AMV) = β0 + Σ β_k z(log factor_k)
  6. 与截图 0AMV（211 天）做外部校验

注意：当前股票池是“当前仍在上市”的股票，2010-2023 存在幸存者偏差；
生成的历史 0AMV 是研究序列，不是指南针官方数据。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache_market"
DAILY_CSV = HERE / "amv_market_daily.csv"
FIT_JSON = HERE / "amv_market_fit.json"
PROGRESS = CACHE / "progress.json"
LAMBDA = 0.9235
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def fetch_json(url: str, referer: str = "https://quote.eastmoney.com/") -> dict:
    request = urllib.request.Request(url, headers={**HEADERS, "Referer": referer})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def market_suffix(code: str) -> tuple[str, str]:
    if code.startswith("6"):
        return "1", "SH"
    if code.startswith(("0", "3")):
        return "0", "SZ"
    return "0", "BJ"


def all_stocks() -> list[dict]:
    stocks = []
    page = 1
    while True:
        url = (
            "https://push2.eastmoney.com/api/qt/clist/get?"
            f"pn={page}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f20"
            "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
            "&fields=f12,f14,f20,f21"
        )
        payload = fetch_json(url)
        data = payload.get("data") or {}
        rows = data.get("diff") or []
        if not rows:
            break
        for row in rows:
            code = str(row.get("f12") or "")
            if not code or not code.startswith(("6", "0", "3")):
                continue
            stocks.append({"code": code, "name": row.get("f14") or "", "total_cap": row.get("f20")})
        total = int(data.get("total") or 0)
        if page * 100 >= total:
            break
        page += 1
        time.sleep(0.05)
    # de-duplicate
    seen = set()
    unique = []
    for stock in stocks:
        if stock["code"] in seen:
            continue
        seen.add(stock["code"])
        unique.append(stock)
    return unique


def get_kline(code: str) -> list[dict]:
    market, _ = market_suffix(code)
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
        f"secid={market}.{code}&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=0&beg=20090101&end=20261116&lmt=1000000"
    )
    payload = fetch_json(url)
    result = []
    for line in payload.get("data", {}).get("klines") or []:
        parts = line.split(",")
        if len(parts) < 11:
            continue
        try:
            result.append(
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
    return result


def get_equity(code: str) -> list[dict]:
    _, suffix = market_suffix(code)
    query = urllib.parse.urlencode(
        {
            "reportName": "RPT_F10_EH_EQUITY",
            "columns": "ALL",
            "filter": f'(SECUCODE="{code}.{suffix}")',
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
                    "float": float(row.get("UNLIMITED_SHARES") or 0),
                    "free": float(row.get("FREELIQCI_SHARES") or row.get("FREE_SHARES") or 0),
                }
            )
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda item: item["date"])
    return rows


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


def process_stock(stock: dict) -> tuple[str, dict[str, list[float]], int]:
    code = stock["code"]
    kline = get_kline(code)
    if len(kline) < 100:
        return code, {}, 0
    equity = get_equity(code)
    if not equity:
        return code, {}, 0

    daily: dict[str, list[float]] = {}
    active = 0.0
    count = 0
    for bar in kline:
        day = bar["date"]
        close = bar["close"]
        turnover = bar["turnover"]
        if close <= 0 or turnover < 0:
            continue
        shares = shares_at(equity, day)
        if not shares:
            continue
        float_shares, free_shares = shares
        # 用成交量/流通股本自算换手率，避免东财 f61 可能采用自由流通股本口径。
        q = bar["volume"] * 100.0 / float_shares
        q = min(max(q, 0.0), 1.0)
        active = q + LAMBDA * (1.0 - q) * active
        if day < "2010-01-01":
            continue
        row = daily.get(day)
        if row is None:
            row = [0.0] * 8
            daily[day] = row
        weight = float_shares * active / 1e8
        row[0] += close * weight
        row[1] += close * float_shares / 1e8
        row[2] += close * free_shares / 1e8
        row[3] += bar["amount"] / 1e8
        row[4] += 1
        row[5] += bar["open"] * weight
        row[6] += bar["high"] * weight
        row[7] += bar["low"] * weight
        count += 1
    return code, daily, count


def merge(daily: dict[str, list[float]], incoming: dict[str, list[float]]) -> None:
    for day, values in incoming.items():
        row = daily.get(day)
        if row is None:
            daily[day] = values[:]
        else:
            for index in range(8):
                row[index] += values[index]


def save_daily(daily: dict[str, list[float]]) -> None:
    with DAILY_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "amv", "float_mv", "free_mv", "amount", "count", "open", "high", "low"])
        for day in sorted(daily):
            row = daily[day]
            writer.writerow([day] + [round(value, 4) for value in row])


def load_progress() -> set[str]:
    if PROGRESS.exists():
        try:
            return set(json.loads(PROGRESS.read_text(encoding="utf-8")).get("done") or [])
        except Exception:
            return set()
    return set()


def save_progress(done: set[str]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    PROGRESS.write_text(json.dumps({"done": sorted(done)}, ensure_ascii=False), encoding="utf-8")


def build_market(workers: int, limit: int | None) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    done = load_progress()
    print(f"done cache: {len(done)}")
    stocks = all_stocks()
    if limit:
        stocks = stocks[:limit]
    pending = [stock for stock in stocks if stock["code"] not in done]
    print(f"universe={len(stocks)}, pending={len(pending)}, workers={workers}")

    daily: dict[str, list[float]] = {}
    if DAILY_CSV.exists():
        with DAILY_CSV.open("r", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                daily[row["date"]] = [
                    float(row["amv"]),
                    float(row["float_mv"]),
                    float(row["free_mv"]),
                    float(row["amount"]),
                    float(row["count"]),
                    float(row["open"]),
                    float(row["high"]),
                    float(row["low"]),
                ]
        print(f"resume daily rows: {len(daily)}")

    lock = threading.Lock()
    failed: list[str] = []
    completed = 0
    started = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(process_stock, stock): stock for stock in pending}
        for future in as_completed(futures):
            stock = futures[future]
            try:
                code, incoming, count = future.result()
            except Exception as exc:
                failed.append(f"{stock['code']} {stock['name']}: {exc}")
                print(f"! {stock['code']} {stock['name']}: {exc}")
                continue
            with lock:
                merge(daily, incoming)
                done.add(code)
                completed += 1
                if completed % 100 == 0:
                    save_daily(daily)
                    save_progress(done)
                    elapsed = time.time() - started
                    speed = completed / elapsed if elapsed else 0
                    print(
                        f"[{completed}/{len(pending)}] {stock['code']} {stock['name']} "
                        f"rows={count} dates={len(daily)} speed={speed:.2f}/s"
                    )
    save_daily(daily)
    save_progress(done)
    save_model_ohlc()
    print(f"completed={completed}, failed={len(failed)}, dates={len(daily)}")
    if failed:
        (CACHE / "failed.txt").write_text("\n".join(failed), encoding="utf-8")


def save_model_ohlc() -> None:
    rows = load_daily()
    path = HERE.parent / "data" / "amv_model_ohlc.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "open", "high", "low", "close"])
        for row in rows:
            open_ = row["open"]
            close = row["amv"]
            high = max(row["high"], open_, close)
            low = min(row["low"], open_, close)
            writer.writerow([row["date"], round(open_, 2), round(high, 2), round(low, 2), round(close, 2)])
    print(f"saved {path} ({len(rows)} rows)")


def load_daily() -> list[dict]:
    rows = []
    with DAILY_CSV.open("r", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                {
                    "date": row["date"],
                    "amv": float(row["amv"]),
                    "float_mv": float(row["float_mv"]),
                    "free_mv": float(row["free_mv"]),
                    "amount": float(row["amount"]),
                    "count": float(row["count"]),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                }
            )
    rows.sort(key=lambda item: item["date"])
    return rows


def fit_market() -> dict:
    rows = load_daily()
    if len(rows) < 500:
        raise RuntimeError("市场日序列不足，先运行 build")
    for index, row in enumerate(rows):
        if index < 250:
            continue
        row["mem250"] = statistics.mean(item["amount"] for item in rows[index - 249 : index + 1])
        row["mem120"] = statistics.mean(item["amount"] for item in rows[index - 119 : index + 1])
        row["mem90"] = statistics.mean(item["amount"] for item in rows[index - 89 : index + 1])
    rows = [row for row in rows if "mem250" in row]
    train = [row for row in rows if "2010-01-01" <= row["date"] <= "2023-12-31"]
    test = [row for row in rows if "2024-01-01" <= row["date"] <= "2026-11-16"]
    features = [
        ("mem250", "log 250日成交记忆"),
        ("mem120", "log 120日成交记忆"),
        ("mem90", "log 90日成交记忆"),
        ("float_mv", "log 流通市值"),
        ("free_mv", "log 自由流通市值"),
        ("amount", "log 当日成交"),
    ]

    def raw(row):
        return [math.log(max(row[key], 1e-9)) for key, _ in features]

    means = []
    stds = []
    for index in range(len(features)):
        column = [raw(row)[index] for row in train]
        means.append(statistics.mean(column))
        std = statistics.pstdev(column)
        stds.append(std if std > 1e-12 else 1.0)

    def design(row):
        return [1.0] + [
            (raw(row)[i] - means[i]) / stds[i] for i in range(len(features))
        ]

    def target(row):
        return math.log(row["amv"])

    n = len(features) + 1
    xtx = [[0.0] * n for _ in range(n)]
    xty = [0.0] * n
    for row in train:
        x = design(row)
        y = target(row)
        for i in range(n):
            xty[i] += x[i] * y
            for j in range(n):
                xtx[i][j] += x[i] * x[j]
    for i in range(n):
        xtx[i][i] += 1e-10
    coefficient = solve(xtx, xty)

    def predict(row):
        x = design(row)
        return sum(coefficient[i] * x[i] for i in range(n))

    def metrics(data):
        mean_y = statistics.mean(target(row) for row in data)
        sq = 0.0
        total = 0.0
        errors = []
        for row in data:
            pred = predict(row)
            actual = target(row)
            sq += (pred - actual) ** 2
            total += (actual - mean_y) ** 2
            estimate = math.exp(pred)
            errors.append(abs(estimate - row["amv"]) / row["amv"] * 100)
        return {
            "n": len(data),
            "r2": 1 - sq / total if total else None,
            "maePct": statistics.mean(errors),
            "medianAePct": statistics.median(errors),
        }

    # external validation against screenshot series
    screenshot = {}
    screenshot_path = HERE.parent / "data" / "amv_digitized.csv"
    if screenshot_path.exists():
        with screenshot_path.open("r", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                screenshot[row["date"]] = float(row["close"])
    common = sorted(set(screenshot) & {row["date"] for row in rows})
    generated = {row["date"]: row["amv"] for row in rows}
    validation = None
    if common:
        ratios = [generated[day] / screenshot[day] for day in common]
        scale = statistics.median(ratios)
        mae = statistics.mean(abs(generated[day] - screenshot[day] * scale) for day in common)
        validation = {
            "commonDays": len(common),
            "first": common[0],
            "last": common[-1],
            "medianRatio": scale,
            "scaledMae": mae,
            "generatedLast": generated[common[-1]],
            "screenshotLast": screenshot[common[-1]],
        }

    return {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "rows": len(rows),
        "first": rows[0]["date"],
        "last": rows[-1]["date"],
        "features": [{"key": key, "label": label} for key, label in features],
        "means": dict(zip([key for key, _ in features], means)),
        "stds": dict(zip([key for key, _ in features], stds)),
        "coefficients": {
            "intercept": coefficient[0],
            **{features[i][0]: coefficient[i + 1] for i in range(len(features))},
        },
        "train": metrics(train),
        "test": metrics(test) if test else None,
        "validation": validation,
    }


def solve(matrix, vector):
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
    parser.add_argument("--mode", choices=["build", "fit", "all"], default="build")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    if args.mode in ("build", "all"):
        build_market(args.workers, args.limit or None)
    if args.mode in ("fit", "all"):
        result = fit_market()
        FIT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
