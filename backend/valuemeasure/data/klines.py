"""个股日线数据：东方财富 K 线接口（A 股 / 港股 / 美股）。

对外只暴露三个函数：
  * normalize(raw)        代码归一化（688126 / sh688126 / 1164.HK / hk01164 / ANT / BABA.N）
  * fetch_daily(info)     拉取前复权日线
  * demo_daily(info)      网络不可达时的确定性演示序列（明确标记 source=demo）

返回的 bars 与 engine.indicator.analyze 的输入一致：
{date, open, high, low, close, volume}
"""

from __future__ import annotations

import json
import random
import re
from datetime import date, timedelta

from ..config import HTTP_TIMEOUT
from ..utils.errors import DataSourceError, ValidationError
from ..utils.net import HttpFetchError, fetch_text

EASTMONEY_KLINE_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    "?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
    "&klt=101&fqt=1&end=20500101&lmt={limit}"
)

TENCENT_KLINE_URL = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    "?param={symbol},day,,,{limit},qfq"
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

KNOWN_NAMES = {
    "688126": "沪硅产业",
    "600977": "中国电影",
    "01164": "中广核矿业",
    "ANT": "Anthropic",
}

# 东方财富美股交易所前缀：105 纳斯达克 / 106 纽交所 / 107 美交所；
# 腾讯美股代码后缀与之一一对应。用户只输入 ANT 时，依次尝试三个交易所。
US_EASTMONEY_PREFIXES = ("105", "106", "107")
US_PREFIX_TENCENT = {"105": "OQ", "106": "N", "107": "AM"}
US_EXCHANGE_PREFIX: dict[str, str | None] = {
    "NASDAQ": "105",
    "NAS": "105",
    "NYSE": "106",
    "AMEX": "107",
    "US": None,
}
US_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9]{0,9}(?:[.\-][A-Z0-9]{1,4})?$")

DEMO_ANCHORS = {
    "688126": 23.0,
    "600977": 15.0,
    "01164": 1.9,
}


def demo_available(code: str) -> bool:
    """只有内置锚点的示例标的才允许用演示日线兜底，避免给真实标的伪造行情。"""
    return str(code) in DEMO_ANCHORS

A_SHARE_MARKETS = ("SH", "SZ", "BJ")


def _us_info(code: str, prefix: str | None = None) -> dict:
    order = list(US_EASTMONEY_PREFIXES)
    if prefix in order:
        order.remove(prefix)
        order.insert(0, prefix)
    return {
        "code": code,
        "market": "US",
        "secid": f"{order[0]}.{code}",
        "secids": [f"{p}.{code}" for p in order],
        "tencent_symbols": [f"us{code}.{US_PREFIX_TENCENT[p]}" for p in order],
        "currency": "USD",
        "wide": True,
        "board": "美股",
    }


def normalize(raw: str) -> dict:
    """把各种写法的代码统一成 {code, market, secid, currency, wide}。"""
    text = str(raw or "").strip().upper().replace(" ", "")
    if not text:
        raise ValidationError("请输入股票代码，例如 688126 / 600977 / 01164 / ANT")

    # 美股显式写法：105.ANT / NASDAQ:ANT / ANT.US / ANT.OQ / ANT.N
    us_prefix: str | None = None
    explicit_us = False
    match = re.match(r"^(105|106|107)\.(.+)$", text)
    if match:
        us_prefix, text = match.group(1), match.group(2)
        explicit_us = True
    else:
        match = re.match(r"^(NASDAQ|NAS|NYSE|AMEX|US)[:.](.+)$", text)
        if match:
            us_prefix = US_EXCHANGE_PREFIX[match.group(1)]
            text = match.group(2)
            explicit_us = True
        else:
            for suffix, prefix in ((".US", None), (".OQ", "105"), (".N", "106"), (".AM", "107")):
                if text.endswith(suffix) and len(text) > len(suffix):
                    text = text[: -len(suffix)]
                    us_prefix = prefix
                    explicit_us = True
                    break

    suffix = ""
    if not explicit_us:
        if "." in text:
            head, _, tail = text.partition(".")
            if tail in {"SH", "SZ", "BJ", "HK"}:
                text, suffix = head, tail
        if len(text) > 2 and text[:2] in {"SH", "SZ", "BJ", "HK"} and text[2:].isdigit():
            suffix = text[:2]
            text = text[2:]

    if explicit_us:
        if not US_TICKER_RE.match(text):
            raise ValidationError(f"无法识别的美股代码：{raw}")
        return _us_info(text, us_prefix)

    if not text.isdigit():
        # 纯字母 / 带类别后缀的美股代码，如 ANT、BRK.B、BF-B
        if US_TICKER_RE.match(text):
            return _us_info(text)
        raise ValidationError(f"无法识别的股票代码：{raw}")

    if suffix == "HK" or len(text) <= 5:
        code = text.zfill(5)
        return {
            "code": code,
            "market": "HK",
            "secid": f"116.{code}",
            "currency": "HKD",
            "wide": True,
            "board": "港股",
        }

    if len(text) != 6:
        raise ValidationError(f"股票代码需为 6 位数字（A 股）、5 位（港股）或字母代码（美股）：{raw}")

    code = text
    if code.startswith(("600", "601", "603", "605", "688", "689")):
        market, prefix = "SH", "1"
    elif code.startswith(("000", "001", "002", "003", "300", "301")):
        market, prefix = "SZ", "0"
    elif code.startswith(("8", "4", "920")):
        market, prefix = "BJ", "0"
    else:
        raise ValidationError(f"无法识别的 A 股代码：{code}")

    if code.startswith("68"):
        board = "科创板"
    elif code.startswith("30"):
        board = "创业板"
    elif market == "BJ":
        board = "北交所"
    elif market == "SH":
        board = "沪市A股"
    else:
        board = "深市A股"
    return {
        "code": code,
        "market": market,
        "secid": f"{prefix}.{code}",
        "currency": "CNY",
        "wide": code.startswith(("68", "30", "4", "8", "9")),
        "board": board,
    }


def _fetch_eastmoney(info: dict, limit: int = 520, timeout: float | None = None) -> dict:
    """东方财富前复权日线；返回 {name, bars, source}。

    美股只输入代码时交易所未知，按 secids 依次尝试（105 纳斯达克 / 106 纽交所 / 107 美交所）。
    网络不可达时直接失败交给腾讯兜底，不为三个前缀重复等待超时。
    """
    data: dict = {}
    for secid in info.get("secids") or [info["secid"]]:
        url = EASTMONEY_KLINE_URL.format(secid=secid, limit=max(60, min(limit, 1200)))
        try:
            text = fetch_text(url, timeout=timeout or HTTP_TIMEOUT, headers=EASTMONEY_HEADERS)
        except HttpFetchError as exc:
            raise DataSourceError(f"行情源不可达：{exc.reason}") from exc
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise DataSourceError("行情源返回了无法解析的响应") from exc
        data = payload.get("data") or {}
        if data.get("klines"):
            break
    klines = data.get("klines") or []
    if not klines:
        raise DataSourceError("未找到该代码的日线数据")

    bars: list[dict] = []
    for row in klines:
        parts = str(row).split(",")
        if len(parts) < 7:
            continue
        try:
            bar = {
                "date": parts[0][:10],
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": float(parts[5]),
            }
        except (TypeError, ValueError):
            continue
        if min(bar["open"], bar["close"], bar["high"], bar["low"]) <= 0:
            continue
        bar["high"] = max(bar["high"], bar["open"], bar["close"])
        bar["low"] = min(bar["low"], bar["open"], bar["close"])
        bars.append(bar)

    if not bars:
        raise DataSourceError("日线数据为空")
    bars.sort(key=lambda item: item["date"])
    return {
        "name": str(data.get("name") or "").strip(),
        "bars": bars,
        "source": "eastmoney",
    }


def _tencent_symbols(info: dict) -> list[str]:
    if info["market"] == "US":
        return list(
            info.get("tencent_symbols")
            or [f"us{info['code']}.{suffix}" for suffix in ("OQ", "N", "AM")]
        )
    if info["market"] == "HK":
        return [f"hk{info['code']}"]
    return [f"{info['market'].lower()}{info['code']}"]


def _fetch_tencent(info: dict, limit: int = 520, timeout: float | None = None) -> dict:
    """腾讯前复权日线（东财限流 / 不可达时的第二来源）。"""
    symbols = _tencent_symbols(info)
    symbol = symbols[0]
    node: dict = {}
    rows: list = []
    for candidate in symbols:
        symbol = candidate
        url = TENCENT_KLINE_URL.format(symbol=symbol, limit=max(60, min(limit, 640)))
        try:
            text = fetch_text(url, timeout=timeout or HTTP_TIMEOUT, headers=TENCENT_HEADERS)
        except HttpFetchError as exc:
            raise DataSourceError(f"腾讯行情源不可达：{exc.reason}") from exc
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise DataSourceError("腾讯行情源返回了无法解析的响应") from exc
        node = (payload.get("data") or {}).get(symbol) or {}
        rows = node.get("qfqday") or node.get("day") or []
        if rows:
            break

    bars: list[dict] = []
    for row in rows:
        if len(row) < 6:
            continue
        try:
            bar = {
                "date": str(row[0])[:10],
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                "volume": float(row[5]),
            }
        except (TypeError, ValueError):
            continue
        if min(bar["open"], bar["close"], bar["high"], bar["low"]) <= 0:
            continue
        bar["high"] = max(bar["high"], bar["open"], bar["close"])
        bar["low"] = min(bar["low"], bar["open"], bar["close"])
        bars.append(bar)

    if not bars:
        raise DataSourceError("腾讯日线数据为空")
    bars.sort(key=lambda item: item["date"])
    name = ""
    quote = (node.get("qt") or {}).get(symbol) or []
    if len(quote) > 1:
        name = str(quote[1] or "").strip()
    return {"name": name, "bars": bars, "source": "tencent"}


def fetch_daily(info: dict, limit: int = 520, timeout: float | None = None) -> dict:
    """按「东财 → 腾讯」顺序取日线，全部失败才抛错。

    timeout 是单个行情源的超时上限（秒），不传时用全局 HTTP_TIMEOUT；
    跟踪清单刷新会传更短的超时，避免一只标的把整批拖死。
    """
    errors: list[str] = []
    for fetcher in (_fetch_eastmoney, _fetch_tencent):
        try:
            return fetcher(info, limit, timeout=timeout)
        except DataSourceError as exc:
            errors.append(str(exc))
    raise DataSourceError("；".join(errors) or "行情源不可达")


def _trading_dates(count: int) -> list[str]:
    days: list[date] = []
    cursor = date.today()
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor -= timedelta(days=1)
    return [item.isoformat() for item in reversed(days)]


def demo_daily(info: dict, count: int = 320) -> dict:
    """确定性演示序列：同一代码每次生成完全一致，用于断网演示。"""
    code = info["code"]
    anchor = DEMO_ANCHORS.get(code)
    if anchor is None:
        anchor = 8.0 + (sum(ord(char) for char in code) % 4200) / 100.0

    rng = random.Random(f"{code}|{info['market']}")
    price = anchor * 0.72
    closes: list[float] = []
    for _ in range(count):
        price = max(0.2, price * (1 + 0.0011 + rng.gauss(0, 0.021)))
        closes.append(price)
    scale = anchor / closes[-1] if closes[-1] else 1.0
    closes = [value * scale for value in closes]

    base_volume = 30_000_000 if info["market"] == "HK" else 420_000
    dates = _trading_dates(count)
    bars: list[dict] = []
    previous = closes[0]
    for index, close in enumerate(closes):
        open_price = previous * (1 + rng.gauss(0, 0.006))
        high = max(open_price, close) * (1 + abs(rng.gauss(0, 0.008)))
        low = min(open_price, close) * (1 - abs(rng.gauss(0, 0.008)))
        swing = abs(close / previous - 1) if previous else 0
        volume = abs(rng.gauss(1.0, 0.4)) * base_volume * (1 + swing * 18)
        bars.append(
            {
                "date": dates[index],
                "open": round(open_price, 3),
                "high": round(high, 3),
                "low": round(max(0.01, low), 3),
                "close": round(close, 3),
                "volume": round(volume, 0),
            }
        )
        previous = close

    return {
        "name": KNOWN_NAMES.get(code, code),
        "bars": bars,
        "source": "demo",
    }
