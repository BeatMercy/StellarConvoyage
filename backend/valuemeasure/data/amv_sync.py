"""0AMV 每日同步：用东财全 A 实时快照增量更新 AMV。

每个交易日收盘后拉取一次全 A 快照（约 56 页），按活跃筹码池公式
计算当日 0AMV 的开/高/低/收，追加到 AMV 序列与 candles 表。
首次同步用最近一根 AMV 收盘做水平校准，之后保持同一比例，避免跳变。

这不是指南针官方接口：历史 211 天仍是指南针截图数字化，新增日来自
东财全 A 重建；数据源在序列中标记为 eastmoney_sync。
"""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from datetime import date, datetime, time as dt_time, timedelta, timezone

from ..db import Database

logger = logging.getLogger("valuemeasure.amv_sync")

LAMBDA = 0.9235
MARKET_TZ = timezone(timedelta(hours=8))
MARKET_CLOSE = dt_time(15, 5)
PAGE_SIZE = 100
CLIST_URL = (
    "https://push2.eastmoney.com/api/qt/clist/get?"
    "pn={page}&pz=%d&po=1&np=1&fltt=2&invt=2&fid=f20"
    "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
    "&fields=f2,f5,f8,f12,f15,f16,f17,f18,f21" % PAGE_SIZE
)
INDEX_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
    "secid=1.000001&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f53&klt=101&fqt=0&beg=20260101&end=20991231&lmt=10"
)
TENCENT_BATCH_URL = "https://qt.gtimg.cn/q={symbols}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def _fetch_json(url: str, attempts: int = 4) -> dict:
    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # 东财偶尔直接断开连接
            last_error = exc
            if attempt < attempts - 1:
                logger.warning("东财请求失败，重试 %d/%d：%s", attempt + 1, attempts - 1, exc)
                time.sleep(0.8 * (2**attempt))
    raise RuntimeError(f"东财请求失败：{last_error}")


def latest_trade_date() -> str:
    payload = _fetch_json(INDEX_URL)
    lines = payload.get("data", {}).get("klines") or []
    if not lines:
        return date.today().isoformat()
    return lines[-1].split(",")[0]


def fetch_snapshot() -> tuple[str, list[dict]]:
    rows: list[dict] = []
    page = 1
    total = 0
    while True:
        payload = _fetch_json(CLIST_URL.format(page=page))
        data = payload.get("data") or {}
        batch = data.get("diff") or []
        total = int(data.get("total") or 0)
        if not batch:
            break
        rows.extend(batch)
        if page * PAGE_SIZE >= total:
            break
        page += 1
    if not rows:
        raise RuntimeError("东财全 A 快照为空")
    return latest_trade_date(), rows


def _fetch_tencent_batch(symbols: list[str]) -> tuple[str | None, list[dict]]:
    url = TENCENT_BATCH_URL.format(symbols=",".join(symbols))
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(request, timeout=20) as response:
                text = response.read().decode("gbk", errors="replace")
            rows: list[dict] = []
            quote_date = None
            for line in text.split(";"):
                if '="' not in line:
                    continue
                body = line.split('="', 1)[1].rsplit('";', 1)[0]
                parts = body.split("~")
                if len(parts) < 45 or not parts[2]:
                    continue
                try:
                    price = float(parts[3])
                    prev = float(parts[4])
                    open_ = float(parts[5])
                    volume = float(parts[6])
                    high = float(parts[33])
                    low = float(parts[34])
                    turnover = float(parts[38] or 0)
                    float_cap_yi = float(parts[44] or 0)
                except (TypeError, ValueError):
                    continue
                if price <= 0 or open_ <= 0 or high <= 0 or low <= 0:
                    continue
                raw_time = parts[30] if len(parts) > 30 else ""
                if len(raw_time) >= 8 and raw_time[:8].isdigit():
                    quote_date = f"{raw_time[0:4]}-{raw_time[4:6]}-{raw_time[6:8]}"
                code = str(parts[2])
                # 腾讯科创板（688/689）成交量单位是股，其余 A 股是手；
                # 统一换算成「手」，与 Eastmoney f5 及同步公式保持一致。
                if code.startswith(("688", "689")):
                    volume = volume / 100.0
                rows.append(
                    {
                        "f12": code,
                        "f2": price,
                        "f17": open_,
                        "f15": high,
                        "f16": low,
                        "f18": prev,
                        "f5": volume,
                        "f8": turnover,
                        "f21": float_cap_yi * 1e8,
                    }
                )
            return quote_date, rows
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.8 * (2**attempt))
    raise RuntimeError(f"腾讯行情请求失败：{last_error}")


def fetch_snapshot_tencent(database: Database) -> tuple[str, list[dict]]:
    """东财 clist 失败时的备用全 A 快照：腾讯批量行情。

    股票池来自已持久化的 amv_stock_state；腾讯字段 44 为流通市值（亿元）。
    """
    codes = list(database.amv_states().keys())
    if not codes:
        raise RuntimeError("没有可用的逐股状态，无法使用腾讯备用源")
    symbols = []
    for code in codes:
        if code.startswith("6"):
            symbols.append(f"sh{code}")
        elif code.startswith(("0", "3")):
            symbols.append(f"sz{code}")
    quote_date = None
    rows: list[dict] = []
    batch_size = 60
    for start in range(0, len(symbols), batch_size):
        date_part, batch = _fetch_tencent_batch(symbols[start : start + batch_size])
        quote_date = quote_date or date_part
        rows.extend(batch)
        time.sleep(0.02)
    if not rows:
        raise RuntimeError("腾讯全 A 快照为空")
    return quote_date or date.today().isoformat(), rows


def _steady_active(q: float) -> float:
    if q <= 0:
        return 0.0
    if q >= 1:
        return 1.0
    return q / (1.0 - LAMBDA * (1.0 - q))


def is_final_trade_date(trade_date: str, now: datetime | None = None) -> bool:
    """判断 trade_date 的收盘快照是否已经定型。

    盘中快照如果写入并锁定当天数据，会把盘中换手/价格固化成一整天的
    0AMV，导致日涨跌幅明显偏离收盘口径。因此盘中只跳过、不落库；收盘后
    再按上一交易日状态重算当天。
    """
    current = now or datetime.now(MARKET_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=MARKET_TZ)
    else:
        current = current.astimezone(MARKET_TZ)
    today = current.date().isoformat()
    if trade_date < today:
        return True
    if trade_date > today:
        return False
    return current.time() >= MARKET_CLOSE


def sync_daily(database: Database, now: datetime | None = None) -> dict:
    source = "eastmoney_sync"
    try:
        trade_date, rows = fetch_snapshot()
    except Exception as exc:
        logger.warning("东财全 A 快照失败，改用腾讯批量行情：%s", exc)
        trade_date, rows = fetch_snapshot_tencent(database)
        source = "tencent_sync"
    if not is_final_trade_date(trade_date, now):
        latest = database.latest("AMV")
        return {
            "date": latest["date"] if latest else trade_date,
            "skipped": True,
            "reason": "market open",
            "stocks": 0,
            "close": latest["value"] if latest else None,
            "source": latest["source"] if latest else source,
        }
    if database.get_meta("amv_final_date") == trade_date:
        latest = database.latest("AMV")
        return {
            "date": trade_date,
            "skipped": True,
            "reason": "already synced",
            "stocks": 0,
            "close": latest["value"] if latest else None,
            "source": latest["source"] if latest else "eastmoney_sync",
        }

    states = database.amv_states_before(trade_date)
    totals = [0.0, 0.0, 0.0, 0.0]  # open, high, low, close
    new_states = []
    used = 0
    market_cap = 0.0
    market_move = 0.0
    for row in rows:
        code = str(row.get("f12") or "").strip()
        if not code:
            continue
        try:
            close = float(row.get("f2") or 0)
            open_ = float(row.get("f17") or 0)
            high = float(row.get("f15") or 0)
            low = float(row.get("f16") or 0)
            prev_close = float(row.get("f18") or 0)
            float_cap = float(row.get("f21") or 0)
            turnover = float(row.get("f8") or 0)
            volume = float(row.get("f5") or 0)
            change_pct = float(row.get("f3") or 0)
        except (TypeError, ValueError):
            continue
        if close <= 0 or open_ <= 0 or high <= 0 or low <= 0:
            continue
        float_shares = float_cap / close if close else 0
        if float_shares <= 0:
            continue
        # 统一用 成交量 × 100 / 流通股本 自算换手率，避免行情字段口径漂移。
        q = volume * 100.0 / float_shares if volume > 0 else 0.0
        if q <= 0:
            q = turnover / 100.0
        q = min(max(q, 0.0), 1.0)
        previous = states.get(code)
        if previous:
            active = q + LAMBDA * (1.0 - q) * previous["active"]
        else:
            active = _steady_active(q)
        active = min(max(active, 0.0), 1.0)
        weight = float_shares * active / 1e8
        open_ = min(max(open_, low), high)
        close = min(max(close, low), high)
        totals[0] += open_ * weight
        totals[1] += high * weight
        totals[2] += low * weight
        totals[3] += close * weight
        if float_cap > 0:
            market_cap += float_cap
            if prev_close > 0:
                market_move += float_cap * (close / prev_close - 1.0)
            elif change_pct:
                market_move += float_cap * (change_pct / 100.0)
        new_states.append((code, trade_date, active, float_shares, close))
        used += 1

    if used == 0 or totals[3] <= 0:
        raise RuntimeError("全 A 快照没有可用行情")

    raw_close = totals[3]
    market_return = (market_move / market_cap) if market_cap else 0.0
    stored_scale = database.get_meta("amv_sync_scale")
    if stored_scale:
        try:
            scale = float(stored_scale)
        except ValueError:
            scale = 0.0
        if scale <= 0:
            stored_scale = None
    if stored_scale:
        close_v = round(raw_close * scale, 2)
    else:
        last = database.latest("AMV")
        if last and last["value"] > 0:
            target_close = last["value"] * (1.0 + market_return)
            scale = target_close / raw_close
            close_v = round(target_close, 2)
        else:
            scale = 1.0
            close_v = round(raw_close, 2)

    open_v, high_v, low_v = [round(value * scale, 2) for value in totals[:3]]
    high_v = max(high_v, open_v, close_v)
    low_v = min(low_v, open_v, close_v)

    database.upsert_many("AMV", [(trade_date, close_v)], source)
    database.upsert_candles("AMV", [(trade_date, open_v, high_v, low_v, close_v)], source)
    # 全 A 快照顺手落库：选股直接复用，不再重复抓一次全市场。
    # 只有东财口径能落：腾讯兜底缺涨跌幅 / 成交额 / ROE，写进去会让选股候选池为空
    if source == "eastmoney_sync":
        try:
            from . import screener_data

            database.replace_stock_snapshot(
                trade_date, screener_data.snapshot_rows_from_clist(rows)
            )
        except Exception as exc:  # noqa: BLE001 - 快照失败不影响 AMV 主流程
            logger.warning("全 A 快照落库失败：%s", exc)
    else:
        logger.info("全 A 快照来自腾讯兜底，字段不全，不落快照表")
    database.replace_amv_state_history(trade_date, new_states)
    latest_state_date = database.amv_state_latest_date()
    if not latest_state_date or trade_date >= latest_state_date:
        database.upsert_amv_states(new_states)
    database.set_meta("amv_sync_scale", f"{scale:.10f}")
    database.set_meta("amv_final_date", trade_date)
    logger.info(
        "0AMV 同步 %s：stocks=%d raw=%.2f marketRet=%.4f scale=%.6f close=%.2f",
        trade_date,
        used,
        raw_close,
        market_return,
        scale,
        close_v,
    )
    return {
        "date": trade_date,
        "skipped": False,
        "stocks": used,
        "rawClose": round(raw_close, 2),
        "marketReturnPct": round(market_return * 100, 3),
        "scale": round(scale, 8),
        "open": open_v,
        "high": high_v,
        "low": low_v,
        "close": close_v,
        "source": source,
    }
