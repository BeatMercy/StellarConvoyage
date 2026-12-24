"""24 小时永续合约（暗盘）行情：Hyperliquid HIP-3 自建合约市场。

站点语境里的「暗盘」指加密货币式的 24/7 连续交易标的：例如 trade.xyz 通过
HIP-3 在 Hyperliquid 上架的 ``xyz:ANT``（跟踪 Anthropic 股票，可在周末和
美股休市时段交易）。这与 FINRA 的场外成交（见 data/darkpool.py）是两回事。

要点：
  * 日 K 以 UTC 自然日为界（1d 区间），不是美股交易日，因此会出现周六、周日
    的 K 线 —— 这正是 24/7 标的的证据；
  * 成交 ``v`` 是标的数量的成交（股数），成交额用 ``v × close`` 近似；
  * 预言机价 ``oraclePx`` 通常锚定美股现货，标记价 ``markPx`` 会偏离；
    与美股收盘价的偏离 = 暗盘收盘 ÷ 美股收盘 − 1。
"""

from __future__ import annotations

import json
import time

from ..config import HTTP_TIMEOUT
from ..utils.errors import DataSourceError
from ..utils.net import HttpFetchError, fetch_text

PERP_INFO_URL = "https://api.hyperliquid.xyz/info"
DEFAULT_DEX = "xyz"
SOURCE = "hyperliquid_hip3"
MAX_CANDLE_DAYS = 400


def _post(payload: dict, timeout: float | None = None) -> object:
    body = json.dumps(payload)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Referer": "https://app.hyperliquid.xyz/",
    }
    try:
        text = fetch_text(
            PERP_INFO_URL,
            timeout=timeout or HTTP_TIMEOUT,
            headers=headers,
            body=body,
        )
    except HttpFetchError as exc:
        raise DataSourceError(f"Hyperliquid 暗盘行情不可达：{exc.reason}") from exc
    try:
        return json.loads(text) if text.strip() else None
    except json.JSONDecodeError as exc:
        raise DataSourceError("Hyperliquid 暗盘行情返回了无法解析的响应") from exc


def list_markets(dex: str = DEFAULT_DEX) -> list[dict]:
    """返回该 HIP-3 dex 上架的所有合约（名字形如 ``xyz:ANT``）。"""
    payload = _post({"type": "meta", "dex": dex})
    if not isinstance(payload, dict):
        raise DataSourceError("Hyperliquid 合约列表返回异常")
    universe = payload.get("universe") or []
    return [item for item in universe if isinstance(item, dict) and item.get("name")]


def resolve_coin(
    symbol: str,
    dex: str = DEFAULT_DEX,
    markets: list[dict] | None = None,
) -> str | None:
    """把美股代码映射到 24/7 永续合约名；没有对应合约时返回 None。

    markets 可传入已取好的合约列表，批量同步时避免重复请求。
    """
    code = str(symbol or "").strip().upper()
    if not code:
        return None
    items = markets if markets is not None else list_markets(dex)
    names = {str(item.get("name") or "").upper() for item in items}
    for candidate in (f"{dex}:{code}", f"{code}:{dex}", code):
        if candidate.upper() in names:
            return candidate
    return None


def fetch_context(coin: str, dex: str = DEFAULT_DEX) -> dict:
    """取合约的实时状态：标记价、预言机价、24h 成交额、未平仓量、资金费率。"""
    payload = _post({"type": "metaAndAssetCtxs", "dex": dex})
    if not isinstance(payload, list) or len(payload) < 2:
        raise DataSourceError("Hyperliquid 合约状态返回异常")
    universe = (payload[0] or {}).get("universe") or []
    contexts = payload[1] or []
    names = [str(item.get("name") or "") for item in universe]
    key = str(coin).upper()
    upper_names = [name.upper() for name in names]
    if key not in upper_names:
        raise DataSourceError(f"Hyperliquid 未找到合约 {coin}")
    index = upper_names.index(key)
    ctx = contexts[index] if index < len(contexts) else {}
    meta = universe[index]

    def _f(value) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    return {
        "coin": names[index],
        "markPx": _f(ctx.get("markPx")),
        "midPx": _f(ctx.get("midPx")),
        "oraclePx": _f(ctx.get("oraclePx")),
        "prevDayPx": _f(ctx.get("prevDayPx")),
        "dayNtlVlm": _f(ctx.get("dayNtlVlm")),
        "dayBaseVlm": _f(ctx.get("dayBaseVlm")),
        "openInterest": _f(ctx.get("openInterest")),
        "funding": _f(ctx.get("funding")),
        "premium": _f(ctx.get("premium")),
        "maxLeverage": meta.get("maxLeverage"),
    }


def fetch_daily(coin: str, dex: str = DEFAULT_DEX, days: int = MAX_CANDLE_DAYS) -> list[dict]:
    """取 24/7 日 K（UTC 自然日），返回升序的 {date, open, high, low, close, volume}。"""
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - int(min(days, MAX_CANDLE_DAYS)) * 24 * 3600 * 1000
    payload = _post(
        {
            "type": "candleSnapshot",
            "req": {
                "coin": coin,
                "interval": "1d",
                "startTime": start_ms,
                "endTime": now_ms,
            },
        }
    )
    if not isinstance(payload, list):
        raise DataSourceError("Hyperliquid 日 K 返回异常")

    rows: list[dict] = []
    for candle in payload:
        if not isinstance(candle, dict):
            continue
        stamp = candle.get("t")
        if stamp is None:
            continue
        day = time.strftime("%Y-%m-%d", time.gmtime(float(stamp) / 1000))
        try:
            open_ = float(candle.get("o"))
            high = float(candle.get("h"))
            low = float(candle.get("l"))
            close = float(candle.get("c"))
            volume = float(candle.get("v") or 0.0)
        except (TypeError, ValueError):
            continue
        if min(open_, high, low, close) <= 0:
            continue
        rows.append(
            {
                "date": day,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
            }
        )
    rows.sort(key=lambda item: item["date"])
    return rows


def sync_all(db, symbols: list[str], dex: str = DEFAULT_DEX) -> dict:
    """批量同步若干美股标的的 24/7 永续日 K（全量覆盖写）。

    Hyperliquid 的 candleSnapshot 每次都会返回该合约的全部历史，因此这里
    整段替换，「过往日 K」天然始终是完整的。
    """
    results: list[dict] = []
    markets: list[dict] | None = None
    for symbol in symbols:
        code = str(symbol or "").strip().upper()
        if not code:
            results.append({"symbol": code, "ok": False, "bars": 0, "error": "代码为空"})
            continue
        try:
            if markets is None:
                markets = list_markets(dex)
            coin = resolve_coin(code, dex, markets)
            if not coin:
                results.append({"symbol": code, "ok": False, "bars": 0, "error": "无对应永续合约"})
                continue
            fetched = fetch_daily(coin, dex)
            stored = db.replace_perp_daily(code, fetched, SOURCE) if fetched else 0
            results.append(
                {
                    "symbol": code,
                    "ok": True,
                    "coin": coin,
                    "bars": stored,
                    "first": fetched[0]["date"] if fetched else None,
                    "last": fetched[-1]["date"] if fetched else None,
                    "error": None,
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单个标的失败不影响其它
            results.append({"symbol": code, "ok": False, "bars": 0, "error": str(exc)})
    return {"results": results}
