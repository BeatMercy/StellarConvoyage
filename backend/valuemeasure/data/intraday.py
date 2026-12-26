# -*- coding: utf-8 -*-
"""个股分时（1 分钟）数据：东方财富 trends2 → 腾讯 minute 兜底。

对外只暴露 fetch_series(raw_code, days)：
    {code, name, market, board, currency, source, sourceLabel, dates, sessions}
    sessions[i] = {date, preClose, preCloseExact, bars: [{time, open, high, low, close, volume, amount, avg}]}

字段约定：
  * time   "09:30"（北京时间）
  * volume 单位为股（东财 A 股原始单位是手，这里统一乘 100）
  * amount 单位为元
  * avg    分时均价（累计成交额 / 累计成交量），对应指标公式里的 ZSTJJ

东财 trends2 一次最多返回最近 5 个交易日的分时；腾讯 minute 只有最新一个交易日，
仅在东财不可达时兜底。美股按北京时间自然日分组，含盘前盘后。
"""

from __future__ import annotations

import json
import threading
import time

from ..config import HTTP_TIMEOUT
from ..utils.common import today_iso
from ..utils.errors import DataSourceError, ValidationError
from ..utils.net import HttpFetchError, fetch_text
from . import klines

EASTMONEY_TRENDS_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/trends2/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6,f7,f8"
    "&fields2=f51,f52,f53,f54,f55,f56,f57,f58&iscr=0&ndays={days}"
)

TENCENT_MINUTE_URL = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={symbol}"

# 腾讯多日分时：一次给最近 5 个交易日的分钟线（比 minute/query 多日）
TENCENT_DAYS_URL = "https://web.ifzq.gtimg.cn/appstock/app/day/query?code={symbol}"

# 新浪 1 分钟 K 线：最近 5 个交易日，是东财/腾讯都不可达时的第三兜底
SINA_MINUTE_URL = (
    "https://quotes.sina.cn/cn/api/openapi.php/CN_MarketDataService.getKLineData"
    "?symbol={symbol}&scale=1&ma=no&datalen={datalen}"
)

EASTMONEY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
}

TENCENT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://gu.qq.com/",
    "Accept": "application/json, text/plain, */*",
}

SINA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
    "Accept": "application/json, text/plain, */*",
}

SOURCE_LABELS = {
    "eastmoney": "东方财富 · 分时",
    "tencent": "腾讯行情 · 分时",
    "tencent_days": "腾讯行情 · 多日分时",
    "sina": "新浪财经 · 分时",
    "local": "本地已落库分时",
}

A_SHARE_MARKETS = {"SH", "SZ", "BJ"}

_CACHE: dict[tuple[str, int, str], tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_TODAY = 60  # 最新交易日可能还在跳动
_CACHE_TTL_HISTORY = 900

MAX_DAYS = 5
_RETRY_DELAY = 0.8  # 东财限流时退避重试


def _sina_symbol(info: dict) -> str:
    """新浪代码：sh600977 / sz000001 / hk01164（新浪港股是 5 位补零）。"""
    market = info["market"]
    if market == "HK":
        return f"hk{int(info['code']):05d}"
    if market == "US":
        return f"gb{info['code'].lower()}"
    return f"{market.lower()}{info['code']}"


def _tencent_symbol(info: dict) -> str:
    if info["market"] == "US":
        symbols = info.get("tencent_symbols") or [f"us{info['code']}.OQ"]
        return symbols[0]
    if info["market"] == "HK":
        return f"hk{info['code']}"
    return f"{info['market'].lower()}{info['code']}"


def _number(value) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric


def _bar(time_text: str, close: float, open_: float, high: float, low: float, volume: float, amount: float, avg: float) -> dict:
    open_price = open_ if open_ > 0 else close
    high_price = high if high > 0 else max(open_price, close)
    low_price = low if low > 0 else min(open_price, close)
    return {
        "time": time_text,
        "open": round(open_price, 4),
        "high": round(max(high_price, open_price, close), 4),
        "low": round(min(low_price, open_price, close), 4),
        "close": round(close, 4),
        "volume": round(volume, 0),
        "amount": round(amount, 2),
        "avg": round(avg if avg > 0 else close, 4),
    }



def _previous_close(info: dict, day: str) -> float:
    """批量里最早一天没有昨收时，用日线补一个（失败不影响分时）。"""
    try:
        data = klines.fetch_daily(info, 60)
    except Exception:  # noqa: BLE001 - 昨收只是参考线，缺失时不阻塞
        return 0.0
    if data.get("source") == "demo":
        return 0.0
    previous = [bar["close"] for bar in data.get("bars", []) if str(bar.get("date", "")) < day]
    return float(previous[-1]) if previous else 0.0



def _finalize_bars(bars: list[dict]) -> list[dict]:
    """用分钟价量自算分时均价，修正来源单位不一致导致的异常均价。

    部分来源的成交量单位（手 / 股）与成交额口径不一致时，来源给的均价会偏离
    价格一个数量级（600977 实测差 100 倍）。这里统一用 VWAP 兜底校验：
    来源均价与 VWAP 偏差超过 1% 就整段改用 VWAP，避免污染 ZSTJJ。
    """
    if not bars:
        return bars
    cum_volume = 0.0
    cum_value = 0.0
    vwap: list[float] = []
    for bar in bars:
        volume = max(0.0, float(bar.get("volume") or 0.0))
        cum_volume += volume
        cum_value += volume * float(bar.get("close") or 0.0)
        vwap.append(cum_value / cum_volume if cum_volume > 0 else float(bar.get("close") or 0.0))

    source_avg = bars[-1].get("avg") or 0.0
    reference = vwap[-1] or source_avg
    tolerance = max(abs(reference) * 0.01, 0.01)
    broken = source_avg <= 0 or abs(source_avg - reference) > tolerance

    for index, bar in enumerate(bars):
        if broken:
            bar["avg"] = round(vwap[index], 4)
        else:
            bar["avgSource"] = bar.get("avg")
    bars[-1]["avgRecomputed"] = broken
    return bars


def _fetch_eastmoney(info: dict, days: int, attempts: int = 2) -> dict:
    """东财分时：一次拿到最近 days 个交易日，自带分时均价。

    东财对高频请求会直接断连，这里退避重试一次；仍失败才交给腾讯兜底。
    """
    data: dict = {}
    last_reason = "无响应"
    for attempt in range(max(1, attempts)):
        for secid in info.get("secids") or [info["secid"]]:
            url = EASTMONEY_TRENDS_URL.format(secid=secid, days=days)
            try:
                text = fetch_text(url, timeout=HTTP_TIMEOUT, headers=EASTMONEY_HEADERS)
            except HttpFetchError as exc:
                last_reason = exc.reason
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                last_reason = "响应无法解析"
                continue
            data = payload.get("data") or {}
            if data.get("trends"):
                break
        if data.get("trends"):
            break
        if attempt + 1 < attempts:
            time.sleep(_RETRY_DELAY)

    trends = data.get("trends") or []
    if not trends:
        raise DataSourceError(f"东财分时不可达：{last_reason}")

    lot = 100 if info["market"] in A_SHARE_MARKETS else 1
    grouped: dict[str, list[dict]] = {}
    for row in trends:
        parts = str(row).split(",")
        if len(parts) < 8:
            continue
        stamp = parts[0].strip()
        day, _, clock = stamp.partition(" ")
        if len(day) != 10 or len(clock) < 5:
            continue
        open_ = _number(parts[1]) or 0.0
        close = _number(parts[2]) or 0.0
        high = _number(parts[3]) or 0.0
        low = _number(parts[4]) or 0.0
        volume = _number(parts[5]) or 0.0
        amount = _number(parts[6]) or 0.0
        avg = _number(parts[7]) or 0.0
        if close <= 0:
            continue
        grouped.setdefault(day, []).append(
            _bar(clock[:5], close, open_, high, low, volume * lot, amount, avg)
        )

    if not grouped:
        raise DataSourceError("东财分时数据为空")

    dates = sorted(grouped)
    pre_close = _number(data.get("preClose")) or 0.0
    sessions = []
    for index, day in enumerate(dates):
        bars = grouped[day]
        if index == len(dates) - 1 and pre_close > 0:
            session_pre, exact = pre_close, True
        elif index > 0 and grouped[dates[index - 1]]:
            session_pre, exact = grouped[dates[index - 1]][-1]["close"], False
        else:
            session_pre, exact = 0.0, False
        sessions.append(
            {"date": day, "preClose": round(session_pre, 4), "preCloseExact": exact, "bars": bars}
        )

    for session in sessions:
        session["bars"] = _finalize_bars(session["bars"])
    if sessions and sessions[0]["preClose"] <= 0:
        previous = _previous_close(info, dates[0])
        if previous > 0:
            sessions[0]["preClose"] = round(previous, 4)
            sessions[0]["preCloseExact"] = True

    return {
        "name": str(data.get("name") or "").strip(),
        "source": "eastmoney",
        "sessions": sessions,
    }


def _fetch_tencent(info: dict, days: int) -> dict:  # noqa: ARG001 - 腾讯只有最新一日
    """腾讯分时：仅最新一个交易日，成交量为累计值，需要差分成每分钟量。"""
    symbol = _tencent_symbol(info)
    url = TENCENT_MINUTE_URL.format(symbol=symbol)
    try:
        text = fetch_text(url, timeout=HTTP_TIMEOUT, headers=TENCENT_HEADERS)
    except HttpFetchError as exc:
        raise DataSourceError(f"腾讯分时不可达：{exc.reason}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataSourceError("腾讯分时返回了无法解析的响应") from exc

    node = (payload.get("data") or {}).get(symbol) or {}
    inner = node.get("data")
    rows = inner.get("data") if isinstance(inner, dict) else inner
    rows = rows or []
    if not rows:
        raise DataSourceError("未找到该代码的分时数据")

    raw_date = str((inner.get("date") if isinstance(inner, dict) else None) or node.get("date") or "").strip()
    if len(raw_date) == 8 and raw_date.isdigit():
        day = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
    else:
        day = today_iso()

    bars: list[dict] = []
    prev_volume = 0.0
    prev_amount = 0.0
    for row in rows:
        parts = str(row).split()
        if len(parts) < 3:
            continue
        clock = parts[0]
        if len(clock) == 4 and clock.isdigit():
            clock = f"{clock[:2]}:{clock[2:]}"
        close = _number(parts[1]) or 0.0
        cum_volume = _number(parts[2]) or 0.0
        cum_amount = _number(parts[3]) if len(parts) > 3 else 0.0
        cum_amount = cum_amount or 0.0
        if close <= 0:
            continue
        volume = max(0.0, cum_volume - prev_volume)
        amount = max(0.0, cum_amount - prev_amount)
        avg = cum_amount / cum_volume if cum_volume > 0 and cum_amount > 0 else close
        prev_volume, prev_amount = cum_volume, cum_amount
        bars.append(_bar(clock, close, close, close, close, volume, amount, avg))

    if not bars:
        raise DataSourceError("腾讯分时数据为空")

    bars = _finalize_bars(bars)
    pre_close = _number(node.get("preClose")) or 0.0
    if pre_close <= 0:
        pre_close = _previous_close(info, day)
    return {
        "name": str(node.get("name") or "").strip(),
        "source": "tencent",
        "sessions": [
            {"date": day, "preClose": round(pre_close, 4), "preCloseExact": pre_close > 0, "bars": bars}
        ],
    }


def _sessions_from_grouped(
    grouped: dict[str, list[dict]],
    pre_close: float,
) -> list[dict]:
    """把「日期 → 分钟列表」整理成 sessions，并回填各日昨收。"""
    dates = sorted(grouped)
    sessions: list[dict] = []
    for index, day in enumerate(dates):
        bars = grouped[day]
        if index == len(dates) - 1 and pre_close > 0:
            session_pre, exact = pre_close, True
        elif index > 0 and grouped[dates[index - 1]]:
            session_pre, exact = grouped[dates[index - 1]][-1]["close"], False
        else:
            session_pre, exact = 0.0, False
        sessions.append(
            {
                "date": day,
                "preClose": round(session_pre, 4),
                "preCloseExact": exact,
                "bars": bars,
            }
        )
    for session in sessions:
        session["bars"] = _finalize_bars(session["bars"])
    return sessions


def _fetch_tencent_days(info: dict, days: int) -> dict:
    """腾讯多日分时：一次拿最近 5 个交易日的分钟线。

    成交量 / 成交额是累计值，需要差分成每分钟量。
    """
    symbol = _tencent_symbol(info)
    url = TENCENT_DAYS_URL.format(symbol=symbol)
    try:
        text = fetch_text(url, timeout=HTTP_TIMEOUT, headers=TENCENT_HEADERS)
    except HttpFetchError as exc:
        raise DataSourceError(f"腾讯多日分时不可达：{exc.reason}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataSourceError("腾讯多日分时返回了无法解析的响应") from exc

    node = (payload.get("data") or {}).get(symbol) or {}
    entries = node.get("data") or []
    if not entries:
        raise DataSourceError("腾讯多日分时数据为空")

    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        raw_date = str(entry.get("date") or "")[:8]
        if len(raw_date) != 8 or not raw_date.isdigit():
            continue
        day = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
        bars: list[dict] = []
        prev_volume = 0.0
        prev_amount = 0.0
        for row in entry.get("data") or []:
            parts = str(row).split()
            if len(parts) < 3:
                continue
            clock = parts[0]
            if len(clock) == 4 and clock.isdigit():
                clock = f"{clock[:2]}:{clock[2:]}"
            close = _number(parts[1]) or 0.0
            cum_volume = _number(parts[2]) or 0.0
            cum_amount = _number(parts[3]) if len(parts) > 3 else 0.0
            cum_amount = cum_amount or 0.0
            if close <= 0:
                continue
            volume = max(0.0, cum_volume - prev_volume)
            amount = max(0.0, cum_amount - prev_amount)
            avg = cum_amount / cum_volume if cum_volume > 0 and cum_amount > 0 else close
            prev_volume, prev_amount = cum_volume, cum_amount
            bars.append(_bar(clock, close, close, close, close, volume, amount, avg))
        if bars:
            grouped[day] = bars

    if not grouped:
        raise DataSourceError("腾讯多日分时数据为空")

    quote = node.get("qt") or {}
    pre_close = 0.0
    if isinstance(quote, dict):
        quote = quote.get(symbol) or []
    if isinstance(quote, list) and len(quote) > 4:
        pre_close = _number(quote[4]) or 0.0

    sessions = _sessions_from_grouped(grouped, pre_close)
    if sessions and sessions[0]["preClose"] <= 0:
        previous = _previous_close(info, sessions[0]["date"])
        if previous > 0:
            sessions[0]["preClose"] = round(previous, 4)
            sessions[0]["preCloseExact"] = True

    return {
        "name": str(node.get("name") or klines.KNOWN_NAMES.get(info["code"], "")).strip(),
        "source": "tencent_days",
        "sessions": sessions,
    }


def _fetch_sina(info: dict, days: int) -> dict:
    """新浪 1 分钟 K 线：最近 5 个交易日，东财 / 腾讯都不可达时的第三兜底。

    新浪直接给每分钟的 OHLC、成交量（股）与成交额，均价由累计额/量算出。
    """
    symbol = _sina_symbol(info)
    datalen = max(240, min(6000, int(days) * 260))
    url = SINA_MINUTE_URL.format(symbol=symbol, datalen=datalen)
    try:
        text = fetch_text(url, timeout=HTTP_TIMEOUT, headers=SINA_HEADERS)
    except HttpFetchError as exc:
        raise DataSourceError(f"新浪分时不可达：{exc.reason}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataSourceError("新浪分时返回了无法解析的响应") from exc

    rows = (payload.get("result") or {}).get("data") or []
    if not rows:
        raise DataSourceError("新浪分时数据为空")

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        stamp = str(row.get("day") or "")[:19]
        day, _, clock = stamp.partition(" ")
        if len(day) != 10 or len(clock) < 5:
            continue
        close = _number(row.get("close")) or 0.0
        if close <= 0:
            continue
        open_ = _number(row.get("open")) or close
        high = _number(row.get("high")) or close
        low = _number(row.get("low")) or close
        volume = _number(row.get("volume")) or 0.0
        amount = _number(row.get("amount")) or 0.0
        grouped.setdefault(day, []).append(
            _bar(clock[:5], close, open_, high, low, volume, amount, 0.0)
        )

    if not grouped:
        raise DataSourceError("新浪分时数据为空")

    sessions = _sessions_from_grouped(grouped, 0.0)
    if sessions and sessions[0]["preClose"] <= 0:
        previous = _previous_close(info, sessions[0]["date"])
        if previous > 0:
            sessions[0]["preClose"] = round(previous, 4)
            sessions[0]["preCloseExact"] = True

    return {
        "name": klines.KNOWN_NAMES.get(info["code"], info["code"]),
        "source": "sina",
        "sessions": sessions,
    }


def _cached(info: dict, days: int, source: str, now: float) -> dict | None:
    with _CACHE_LOCK:
        hit = _CACHE.get((info["secid"], days, source))
    if hit and hit[0] > now:
        return hit[1]
    return None


def _stale(info: dict, days: int) -> dict | None:
    """数据源全部失败时，返回最后一次成功的缓存（可能过期）。"""
    with _CACHE_LOCK:
        for source in ("eastmoney", "tencent_days", "sina", "tencent"):
            hit = _CACHE.get((info["secid"], days, source))
            if hit:
                return hit[1]
    return None


def _local_payload(info: dict, db) -> dict | None:
    """只读本地已落库的分时（在线源全挂时的兜底）。"""
    if db is None:
        return None
    series = f"STK:{info['code']}"
    dates = db.intraday_dates(series)
    if not dates:
        return None
    sessions = []
    for day in dates:
        session = db.intraday_session(series, day)
        if session:
            sessions.append(session)
    if not sessions:
        return None
    sessions.sort(key=lambda item: item["date"], reverse=True)
    return {
        "code": info["code"],
        "name": klines.KNOWN_NAMES.get(info["code"], ""),
        "market": info["market"],
        "board": info.get("board"),
        "currency": info["currency"],
        "source": "local",
        "sourceLabel": SOURCE_LABELS["local"],
        "dates": [session["date"] for session in sessions],
        "sessions": sessions,
        "stale": False,
    }


def _merge_local(payload: dict, db, info: dict) -> dict:
    """把在线抓到的新分时写进本地库，并与本地历史合并。

    这样「往日的分时」不再受在线源 5 天窗口限制：每天同步一次，
    本地就会一天天积累出可回看的历史。
    """
    if db is None:
        return payload
    series = f"STK:{info['code']}"
    try:
        for session in payload.get("sessions") or []:
            db.upsert_intraday_bars(
                series,
                session["date"],
                session["bars"],
                payload.get("source") or "unknown",
                session.get("preClose"),
            )
    except Exception:  # noqa: BLE001 - 落库失败不应影响在线返回
        pass

    merged = dict(payload)
    local = _local_payload(info, db)
    if not local:
        return merged

    by_date = {session["date"]: session for session in local.get("sessions") or []}
    for session in payload.get("sessions") or []:
        by_date[session["date"]] = session
    sessions = sorted(by_date.values(), key=lambda item: item["date"], reverse=True)
    merged["sessions"] = sessions
    merged["dates"] = [session["date"] for session in sessions]
    merged["localDates"] = len(local.get("dates") or [])
    return merged


def fetch_series(
    raw_code: str,
    days: int = MAX_DAYS,
    *,
    use_cache: bool = True,
    db=None,
) -> dict:
    """取分时数据。

    顺序：本地已落库的历史 ∪ 在线源最近几天。
      * 在线源 1 分钟级别最多只有 5 个交易日的窗口（东财 / 腾讯 / 新浪都一样），
        所以「往日的分时」靠本地落库累积提供；
      * 每次在线抓到的新数据都会写进 intraday_bars，逐步积累可回看的历史。
    """
    info = klines.normalize(raw_code)
    days = max(1, min(MAX_DAYS, int(days or MAX_DAYS)))
    now = time.time()

    if use_cache:
        for source in ("eastmoney", "tencent_days", "sina", "tencent"):
            hit = _cached(info, days, source, now)
            if hit:
                return hit

    errors: list[str] = []
    result: dict | None = None
    for fetcher in (_fetch_eastmoney, _fetch_tencent_days, _fetch_sina, _fetch_tencent):
        try:
            result = fetcher(info, days)
            break
        except DataSourceError as exc:
            errors.append(str(exc))

    if result is None:
        stale = _stale(info, days)
        if stale:
            payload = dict(stale)
            payload["stale"] = True
            payload["warning"] = "；".join(errors) or "行情源暂时不可用，返回上次成功的数据"
            return _merge_local(payload, db, info)
        local = _local_payload(info, db)
        if local:
            local["warning"] = "；".join(errors) or "行情源暂时不可用，返回本地已落库的分时"
            return local
        raise DataSourceError("；".join(errors) or "分时数据源不可达")

    sessions = result["sessions"]
    dates = [session["date"] for session in sessions]
    payload = {
        "code": info["code"],
        "name": result.get("name") or klines.KNOWN_NAMES.get(info["code"], ""),
        "market": info["market"],
        "board": info.get("board"),
        "currency": info["currency"],
        "source": result["source"],
        "sourceLabel": SOURCE_LABELS.get(result["source"], result["source"]),
        "dates": dates,
        "sessions": sessions,
        "stale": False,
    }

    ttl = _CACHE_TTL_TODAY if dates and dates[-1] >= today_iso() else _CACHE_TTL_HISTORY
    with _CACHE_LOCK:
        _CACHE[(info["secid"], days, result["source"])] = (now + ttl, payload)
    return _merge_local(payload, db, info)


def sync_local(db, codes: list[str] | None = None) -> dict:
    """把在线源最近几天的分时写进本地库（累积可回看的历史）。

    在线路径每天只有 5 天窗口，只有持续落库才能回看任意往日。
    单只失败不影响其他标的。
    """
    items = db.track_items()
    if codes:
        wanted = {str(code).strip() for code in codes if str(code).strip()}
        items = [item for item in items if item["code"] in wanted]

    results: list[dict] = []
    for item in items:
        code = item["code"]
        try:
            payload = fetch_series(code, MAX_DAYS, use_cache=True, db=db)
        except Exception as exc:  # noqa: BLE001 - 单只失败不影响整体
            results.append({"code": code, "ok": False, "error": str(exc)})
            continue
        results.append(
            {
                "code": code,
                "ok": True,
                "source": payload.get("source"),
                "dates": len(payload.get("dates") or []),
                "localDates": len(db.intraday_dates(f"STK:{code}")),
            }
        )
    return {"results": results}


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
