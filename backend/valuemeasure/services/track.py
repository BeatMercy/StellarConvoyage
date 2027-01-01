"""长期跟踪服务：标的清单、指标快照、买卖计划与执行记录。

职责边界：
  * 只读 SQLite 里的日线，调用 engine.indicator 复刻通达信主图指标；
  * 把「指标信号 + 用户买卖计划」合成一句可执行的建议；
  * 网络抓取只发生在 refresh / add，失败时回退到演示日线并明确标注。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from .. import config
from ..data import darkpool, klines, perp
from ..db import Database
from ..engine import indicator
from ..utils.common import now_iso, today_iso
from ..utils.errors import NotFoundError, ValidationError

SERIES_PREFIX = config.TRACK_SERIES_PREFIX
ACTIONS = ("买入", "加仓", "减仓", "清仓", "观察", "备注")
STATUSES = ("watch", "hold", "closed")

DEFAULT_ITEMS: tuple[dict, ...] = (
    {
        "code": "688126",
        "name": "沪硅产业",
        "thesis": (
            "半导体大硅片龙头：300mm 产能爬坡 + 国产替代。"
            "用 J<0 超跌箭头做左侧分批，S1/S2 管住回撤；跌破 BBI 视为趋势转弱。"
        ),
    },
    {
        "code": "600977",
        "name": "中国电影",
        "thesis": (
            "影视发行放映龙头：进口片与春节档 / 暑期档票房弹性。"
            "重点跟踪季度业绩拐点，J<0 且缩量时按计划分批，反弹到短期底部先减一档。"
        ),
    },
    {
        "code": "01164",
        "name": "中广核矿业",
        "thesis": (
            "港股铀矿资源标的：天然铀长协价与核电装机驱动，波动大。"
            "只做右侧确认，S1/S2 出现即执行，不扛单。"
        ),
    },
)

# v1 曾自动写入的题材分组，仅用于识别并清理这批历史数据，不再写入
LEGACY_GROUPS = ("半导体", "影视传媒", "资源周期")
LEGACY_GROUP_MAP = {"688126": "半导体", "600977": "影视传媒", "01164": "资源周期"}

_REFRESH_LOCK = threading.Lock()

# 最近一次刷新的状态（写进 app_meta，前端据此判断是否还需要自动刷新）
_REFRESH_META = "track:refresh"

# 指标分析缓存：清单页每只标的都要跑一遍指标引擎（MA + KDJ + DCBP），
# 单只约 16ms、29 只接近 800ms，而同一批 K 线在两次刷新之间不会变化。
# 以 K 线内容摘要做 key：内容一变 key 就变，缓存自动失效。
_ANALYSIS_CACHE: dict[str, dict] = {}
_ANALYSIS_CACHE_MAX = 512
_ANALYSIS_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
def series_id(code: str) -> str:
    return f"{SERIES_PREFIX}{code}"


def _weekday(day: str) -> int:
    """ISO 日期 → 星期几（0=周一）。"""
    try:
        return date.fromisoformat(str(day)[:10]).weekday()
    except ValueError:
        return 0


def settings() -> indicator.IndicatorSettings:
    return indicator.IndicatorSettings(
        ma_periods=tuple(config.TRACK_MA_PERIODS),
        s1_threshold=config.TRACK_S1_THRESHOLD,
        s2_max_gap=config.TRACK_S2_MAX_GAP,
        buy_window=config.TRACK_BUY_WINDOW,
    )


def _rows_digest(rows: list[dict]) -> str:
    """K 线内容摘要：指标缓存的 key（内容变了摘要就变）。"""
    hasher = hashlib.blake2b(digest_size=16)
    for row in rows:
        hasher.update(
            f"{row.get('date')}|{row.get('open')}|{row.get('high')}|{row.get('low')}"
            f"|{row.get('close')}|{row.get('volume')}".encode("utf-8")
        )
    return hasher.hexdigest()


def _analyze(rows: list[dict], wide: bool) -> dict:
    """跑指标引擎；同一批 K 线只算一次。

    缓存只在进程内有效，且以 K 线内容摘要为 key，不存在脏数据风险。
    """
    key = f"{_rows_digest(rows)}:{'w' if wide else 'n'}"
    with _ANALYSIS_LOCK:
        cached = _ANALYSIS_CACHE.get(key)
    if cached is not None:
        return cached
    analysis = indicator.analyze(rows, settings(), wide=wide)
    with _ANALYSIS_LOCK:
        if len(_ANALYSIS_CACHE) >= _ANALYSIS_CACHE_MAX:
            _ANALYSIS_CACHE.clear()
        _ANALYSIS_CACHE[key] = analysis
    return analysis


def _wide(item: dict) -> bool:
    return item.get("market") in {"HK", "US"} or indicator.is_wide_board(item.get("code", ""))


def _number(value, field: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field} 必须是数字") from exc


def _card(tone: str, title: str, text: str, action: str) -> dict:
    return {"tone": tone, "title": title, "text": text, "action": action}


def _plan_payload(item: dict) -> dict:
    return {
        "buyLow": item.get("buy_low"),
        "buyHigh": item.get("buy_high"),
        "addPrice": item.get("add_price"),
        "target1": item.get("target1"),
        "target2": item.get("target2"),
        "stop": item.get("stop_price"),
        "planPosition": item.get("plan_position"),
        "positionPct": item.get("position_pct") or 0,
        "cost": item.get("cost"),
    }


def _distances(item: dict, price: float) -> dict:
    buy_high = item.get("buy_high")
    target1 = item.get("target1")
    target2 = item.get("target2")
    stop = item.get("stop_price")
    return {
        "toBuyHigh": round((price - buy_high) / buy_high * 100, 2) if buy_high else None,
        "toTarget1": round((target1 - price) / price * 100, 2) if target1 else None,
        "toTarget2": round((target2 - price) / price * 100, 2) if target2 else None,
        "toStop": round((price - stop) / price * 100, 2) if stop else None,
    }


def _advice(item: dict, latest: dict) -> dict:
    flags = latest.get("flags") or {}
    scores = latest.get("scores") or {}
    price = latest.get("close") or 0.0
    position = item.get("position_pct") or 0.0

    if flags.get("s2"):
        return _card(
            "danger",
            "S2 二次派发",
            "S1 之后再现高位放量大阴线，且反抽未过前高 —— 本轮上涨确认结束。",
            "清仓",
        )
    if flags.get("s1"):
        return _card(
            "danger",
            "S1 高位放量大阴线",
            f"位置 {scores.get('position', 0)} / 放量 {scores.get('volume', 0)} / "
            f"阴幅 {scores.get('body', 0)} / 收盘 {scores.get('close', 0)}，合计 {scores.get('total', 0)} 分。",
            "清仓",
        )
    if flags.get("reduce"):
        return _card(
            "warning",
            "减仓信号",
            "买点之后 J 已修复到高位，或价格触及短期底部 / BBI / 长期趋势。",
            "减仓 1/3 ~ 1/2",
        )
    if flags.get("buy"):
        return _card(
            "opportunity",
            "J<0 超跌买点",
            "KDJ 的 J 值跌破 0 后拐头，属于指标定义的左侧买点。",
            "分批买入" if position <= 0 else "可加仓",
        )
    if flags.get("probe"):
        return _card(
            "opportunity",
            "临界买点",
            "J 值从负值回到 0~6 的临界区，力度弱于标准买点。",
            "小仓试探",
        )
    if flags.get("add"):
        return _card(
            "opportunity",
            "超B 加仓",
            "买点后首次单日跌 3% 或累计跌 5%，属于指标的深跌加仓信号。",
            "加仓",
        )

    stop = item.get("stop_price")
    target1 = item.get("target1")
    target2 = item.get("target2")
    buy_low = item.get("buy_low")
    buy_high = item.get("buy_high")

    if stop and price <= stop:
        return _card("danger", "触及止损", f"现价 {price:.2f} 已跌破计划止损 {stop:.2f}。", "止损离场")
    if target2 and price >= target2:
        return _card("warning", "到达第二目标", f"现价 {price:.2f} 已到目标二 {target2:.2f}。", "清仓或留底仓")
    if target1 and price >= target1:
        return _card("warning", "到达第一目标", f"现价 {price:.2f} 已到目标一 {target1:.2f}。", "减仓 1/3")
    if buy_low and buy_high and buy_low <= price <= buy_high:
        return _card(
            "opportunity",
            "进入计划买入区",
            f"现价 {price:.2f} 落在 {buy_low:.2f} ~ {buy_high:.2f} 的买入区间。",
            "分批建仓" if position <= 0 else "可加仓",
        )
    if buy_high and price > buy_high:
        gap = (price - buy_high) / buy_high * 100
        return _card("neutral", "高于买入区", f"现价高于买入区上沿 {gap:.1f}%，等待回落或新信号。", "等待")
    if buy_low and price < buy_low:
        return _card("neutral", "低于买入区", "价格已跌破买入区下沿，先看是否出现 J<0 买点。", "等待企稳")
    return _card("neutral", "等待", "暂无指标信号，按计划区间挂单即可。", "等待")


# --------------------------------------------------------------------------- #
# 快照
# --------------------------------------------------------------------------- #
def _darkpool_snapshot(
    db: Database,
    code: str,
    candle_rows: list[dict],
) -> dict | None:
    """列表用的暗盘摘要：取区间内最后一个有日 K 成交量的场外交易日。"""
    rows = db.darkpool_rows(code)
    if not rows:
        return None
    if candle_rows:
        first_day, last_day = candle_rows[0]["date"], candle_rows[-1]["date"]
        rows = [row for row in rows if first_day <= row["date"] <= last_day]
    if not rows:
        return None
    candles = {row["date"]: row for row in candle_rows}
    for row in reversed(rows):
        total = row["total_volume"]
        if not total:
            continue
        candle = candles.get(row["date"])
        daily_volume = candle["volume"] if candle else None
        if not daily_volume:
            continue
        return {
            "date": row["date"],
            "offShare": round(total / daily_volume * 100, 2),
            "shortRatio": round(row["short_volume"] / total * 100, 2),
        }
    return None


def _perp_snapshot(db: Database, code: str, candle_rows: list[dict]) -> dict | None:
    """清单用的暗盘摘要（只读缓存，不联网）。

    同时用暗盘日 K 跑一遍指标引擎，把信号与建议一并带出，方便在清单里
    直接判断暗盘口径下的趋势与买卖点。
    """
    rows = db.perp_daily_rows(code)
    if not rows:
        return None
    candles = {row["date"]: row for row in candle_rows}
    latest = rows[-1]
    stock = candles.get(latest["date"])
    premium = None
    if stock and stock["close"]:
        premium = round((latest["close"] / stock["close"] - 1) * 100, 2)
    return {
        "date": latest["date"],
        "close": latest["close"],
        "volume": latest["volume"],
        "premium": premium,
    }


def _perp_signal_snapshot(db: Database, code: str) -> dict | None:
    """清单用的暗盘指标信号（与详情页同一套指标引擎）。"""
    rows = db.perp_daily_rows(code)
    if len(rows) < 10:
        return None
    bars = [
        {
            "date": row["date"],
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
        }
        for row in rows
    ]
    analysis = _analyze(bars, True)
    latest = analysis["latest"]
    return {
        "signals": analysis["signals"][-2:],
        "advice": _advice({"position_pct": 0}, latest),
        "latest": {
            "date": latest["date"],
            "close": latest["close"],
            "changePct": latest.get("changePct"),
            "j": latest.get("j"),
            "bbi": latest.get("bbi"),
            "base": latest.get("base"),
            "trend": latest.get("trend"),
            "scores": latest.get("scores"),
        },
    }


def _snapshot(db: Database, item: dict, groups_by_id: dict | None = None) -> dict:
    rows = db.candles(series_id(item["code"]))
    group = (groups_by_id or {}).get(item.get("group_id"))
    payload = {
        "code": item["code"],
        "name": item["name"],
        "market": item["market"],
        "currency": item["currency"],
        "board": item.get("board"),
        "group": {"id": group["id"], "name": group["name"]} if group else None,
        "status": item.get("status") or "watch",
        "thesis": item.get("thesis"),
        "plan": _plan_payload(item),
        "pending": not rows,
        "latest": None,
        "signals": [],
        "advice": _card("neutral", "等待行情", "尚未同步日线，点击「同步行情」拉取数据。", "—"),
        "distance": {},
        "spark": [],
        "source": None,
        "first": None,
        "last": None,
        "count": 0,
        "darkpool": None,
        "perp": None,
    }
    if not rows:
        return payload

    analysis = _analyze(rows, _wide(item))
    latest = analysis["latest"]
    payload.update(
        {
            "latest": latest,
            "signals": analysis["signals"][-4:],
            "advice": _advice(item, latest),
            "distance": _distances(item, latest["close"]),
            "spark": [bar["close"] for bar in analysis["bars"][-60:]],
            "source": rows[-1].get("source"),
            "first": rows[0]["date"],
            "last": rows[-1]["date"],
            "count": len(rows),
        }
    )
    if item.get("market") == "US":
        payload["darkpool"] = _darkpool_snapshot(db, item["code"], rows)
        payload["perp"] = _perp_snapshot(db, item["code"], rows)
        perp_signals = _perp_signal_snapshot(db, item["code"])
        if perp_signals and payload.get("perp"):
            payload["perp"].update(perp_signals)
    return payload


def _expected_last_day(now: datetime | None = None) -> str:
    """按 A 股交易时段推算“此刻应该已经有的最后一根日线”。

    日线要等收盘（15:05 之后）才落库成一根 bar，所以盘中不能把当天算作期望日：
    否则整个交易日 summary.stale 恒为 true，每次打开页面都会触发一轮全量刷新。
    """
    moment = now or datetime.now()
    day = moment.date()
    minutes = moment.hour * 60 + moment.minute
    if day.weekday() >= 5 or minutes < 15 * 60 + 5:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def _summary(items: list[dict]) -> dict:
    total = len(items)
    holding = sum(1 for item in items if (item["plan"].get("positionPct") or 0) > 0)
    pending = sum(1 for item in items if item["pending"])
    signal_count = sum(1 for item in items if item.get("signals") and item["signals"][-1]["date"] == (item.get("last") or ""))
    dates = [item["last"] for item in items if item.get("last")]
    expected = _expected_last_day()
    nearest = None
    for item in items:
        distance = item["distance"].get("toBuyHigh")
        if distance is None or distance <= 0:
            continue
        if nearest is None or distance < nearest["distance"]:
            nearest = {
                "code": item["code"],
                "name": item["name"],
                "distance": distance,
            }
    return {
        "total": total,
        "holding": holding,
        "pending": pending,
        "signalCount": signal_count,
        "asOf": max(dates) if dates else None,
        "expectedAsOf": expected,
        "stale": bool(dates) and max(dates) < expected,
        "nearest": nearest,
    }



def _refresh_state(db: Database) -> dict:
    """最近一次刷新的状态（写在 app_meta 里，前端据此决定要不要自动刷新）。"""
    empty = {
        "lastRefreshAt": None,
        "lastRefreshOk": None,
        "lastRefreshDurationMs": None,
        "lastRefreshError": None,
    }
    raw = db.get_meta(_REFRESH_META)
    if not raw:
        return empty
    try:
        state = json.loads(raw)
    except (TypeError, ValueError):
        return empty
    if not isinstance(state, dict):
        return empty
    return {
        "lastRefreshAt": state.get("at"),
        "lastRefreshOk": state.get("ok"),
        "lastRefreshDurationMs": state.get("durationMs"),
        "lastRefreshError": state.get("error"),
    }


def _note_refresh_state(db: Database, state: dict) -> None:
    try:
        db.set_meta(_REFRESH_META, json.dumps(state, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - 元信息写失败不影响刷新本身
        pass


def watchlist(db: Database) -> dict:
    """分时页签下拉用的清单：代码 / 名称 / 市场 + 买卖计划（不跑指标）。

    带上计划是为了让分时做 T 的价格预测能锚定「下次的买入区间」，
    前端拿到后可以直接在分时图上把买入区画出来。
    """
    items = [
        {
            "code": item["code"],
            "name": item.get("name") or item["code"],
            "market": item.get("market"),
            "board": item.get("board"),
            "currency": item.get("currency"),
            "plan": _plan_payload(item),
        }
        for item in db.track_items()
    ]
    return {"items": items}


def plan_for(db: Database, raw_code: str) -> dict:
    """单只标的的买卖计划：分时价格预测用它锚定买入区间。"""
    code = klines.normalize(raw_code)["code"]
    item = db.track_item(code)
    if not item:
        return {}
    payload = _plan_payload(item)
    payload["status"] = item.get("status")
    return payload

# 动态分组：名单来自最近一次选股结果，不落库，随选股刷新
DYNAMIC_GROUPS = (
    {"kind": "dcbp", "key": "screener:dcbp", "name": "DCBP 选股池"},
    {"kind": "right-side", "key": "screener:right-side", "name": "右侧趋势选股"},
    {"kind": "roi", "key": "screener:roi", "name": "ROI 现金流选股"},
    {"kind": "deep-buy", "key": "screener:deep-buy", "name": "趋势买点选股"},
)


def _dynamic_groups(db: Database, limit: int = 60) -> list[dict]:
    """选股结果生成的动态分组：每次按最近一次选股结果实时生成。"""
    groups: list[dict] = []
    for source in DYNAMIC_GROUPS:
        rows = db.latest_screener_results(source["kind"], limit)
        if not rows:
            continue
        items = [
            {
                "code": row["code"],
                "name": row.get("name") or row["code"],
                "market": row.get("market"),
                "board": row.get("board"),
                "group": {"id": source["key"], "name": source["name"], "dynamic": True},
                "latest": {"close": row.get("close"), "changePct": row.get("change_pct")},
                "signals": [],
                "tags": row.get("tags") or [],
                "reason": row.get("reason"),
                "dynamic": True,
                "source": source["kind"],
            }
            for row in rows
        ]
        run = db.latest_screener_run(source["kind"])
        groups.append(
            {
                "key": source["key"],
                "name": source["name"],
                "dynamic": True,
                "source": source["kind"],
                "count": len(items),
                "asOf": (run or {}).get("as_of"),
                "items": items,
            }
        )
    return groups


def list_payload(db: Database) -> dict:
    groups = db.track_groups()
    groups_by_id = {group["id"]: group for group in groups}
    raw_items = db.track_items()
    raw_items.sort(
        key=lambda item: (
            groups_by_id.get(item.get("group_id") or -1, {}).get("sort", 10**6),
            item.get("group_id") or 0,
        )
    )
    items = [_snapshot(db, item, groups_by_id) for item in raw_items]
    counts: dict = {}
    for item in raw_items:
        counts[item.get("group_id")] = counts.get(item.get("group_id"), 0) + 1
    summary = _summary(items)
    state = _refresh_state(db)
    # 已经成功刷新过、但期望日仍然没有数据 —— 多半是节假日停牌，不再算「过期」，
    # 否则每个节假日都会反复触发全量刷新。
    if summary.get("stale") and state.get("lastRefreshOk"):
        refreshed_day = str(state.get("lastRefreshAt") or "")[:10]
        expected = str(summary.get("expectedAsOf") or "")
        if refreshed_day and expected and refreshed_day >= expected:
            summary["stale"] = False
    summary.update(state)
    return {
        "items": items,
        "groups": [{**group, "count": counts.get(group["id"], 0)} for group in groups],
        "dynamicGroups": _dynamic_groups(db),
        "ungrouped": counts.get(None, 0),
        "summary": summary,
        "settings": {
            "maPeriods": list(config.TRACK_MA_PERIODS),
            "s1Threshold": config.TRACK_S1_THRESHOLD,
            "s2MaxGap": config.TRACK_S2_MAX_GAP,
        },
    }


# --------------------------------------------------------------------------- #
# 明细
# --------------------------------------------------------------------------- #
def detail(db: Database, raw_code: str, limit: int = 260) -> dict:
    return detail_with_source(db, raw_code, limit=limit, source="stock")


def detail_with_source(
    db: Database,
    raw_code: str,
    limit: int = 260,
    source: str = "stock",
) -> dict:
    """个股详情。source='perp' 时改用 24 小时永续暗盘日 K 跑同一套指标。

    暗盘序列与美股现货序列在指标引擎眼里同构（date/open/high/low/close/volume），
    因此 BBI / 短期底部 / 长期趋势 / KDJ / S1-S2 信号与买卖建议可以完全复用。
    """
    code = klines.normalize(raw_code)["code"]
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")
    events = db.track_events(code)
    group_row = db.track_group(item["group_id"]) if item.get("group_id") else None
    result = {
        "item": item,
        "group": {"id": group_row["id"], "name": group_row["name"]} if group_row else None,
        "plan": _plan_payload(item),
        "events": events,
        "pending": False,
        "bars": [],
        "signals": [],
        "latest": None,
        "advice": _card("neutral", "等待行情", "尚未同步日线。", "—"),
        "meta": {"first": None, "last": None, "count": 0, "source": None},
    }
    use_perp = str(source or "stock").lower() in {"perp", "darkpool", "24x7"}
    if use_perp:
        if item.get("market") != "US":
            raise ValidationError("24 小时暗盘日 K 目前仅支持美股")
        rows = [
            {
                "date": row["date"],
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": row["volume"],
                "source": row.get("source"),
            }
            for row in db.perp_daily_rows(code)
        ]
    else:
        rows = db.candles(series_id(code))
    if not rows:
        result["pending"] = True
        result["meta"]["series"] = "perp" if use_perp else "stock"
        return result

    analysis = _analyze(rows, _wide(item))
    bars = analysis["bars"][-max(60, min(limit, 520)) :]
    start_date = bars[0]["date"]
    latest = analysis["latest"]
    result.update(
        {
            "bars": bars,
            "signals": [signal for signal in analysis["signals"] if signal["date"] >= start_date],
            "latest": latest,
            "advice": _advice(item, latest),
            "meta": {
                "first": bars[0]["date"],
                "last": bars[-1]["date"],
                "count": len(bars),
                "source": rows[-1].get("source"),
                "series": "perp" if use_perp else "stock",
            },
        }
    )
    return result


# --------------------------------------------------------------------------- #
# 美股场外（暗盘）日数据
# --------------------------------------------------------------------------- #
def perp_payload(db: Database, raw_code: str, refresh: bool = False) -> dict:
    """24 小时永续合约（暗盘）日 K，并与美股日 K 对齐比较。

    暗盘口径：Hyperliquid HIP-3 自建合约市场（如 trade.xyz 的 ``xyz:ANT``），
    UTC 自然日连续交易，周末不休市；成交额按 ``volume × close`` 近似。
    """
    info = klines.normalize(raw_code)
    code = info["code"]
    if info["market"] != "US":
        raise ValidationError("24 小时暗盘（永续合约）目前仅支持美股")
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")

    coin = perp.resolve_coin(code)
    if not coin:
        raise ValidationError(f"{code} 暂无对应的 24 小时永续合约（暗盘）")

    rows = db.perp_daily_rows(code)
    warning = None
    if refresh or not rows:
        try:
            fetched = perp.fetch_daily(coin)
        except Exception as exc:  # noqa: BLE001 - 有缓存时降级展示缓存
            if not rows:
                raise
            warning = f"暗盘日 K 刷新失败，展示缓存：{exc}"
        else:
            if fetched:
                db.replace_perp_daily(code, fetched, perp.SOURCE)
                rows = db.perp_daily_rows(code)
            elif not rows:
                warning = "Hyperliquid 暂未返回该合约的日 K"

    context: dict = {}
    try:
        context = perp.fetch_context(coin)
    except Exception as exc:  # noqa: BLE001 - 实时状态缺失不影响日 K
        warning = f"{warning}；" if warning else ""
        warning += f"实时状态获取失败：{exc}"

    candles = {row["date"]: row for row in db.candles(series_id(code))}
    out_rows: list[dict] = []
    for row in rows:
        day = row["date"]
        stock = candles.get(day)
        stock_close = stock["close"] if stock else None
        premium = None
        if stock_close:
            premium = round((row["close"] / stock_close - 1) * 100, 2)
        weekday = _weekday(day)
        out_rows.append(
            {
                "date": day,
                "open": round(row["open"], 4),
                "high": round(row["high"], 4),
                "low": round(row["low"], 4),
                "close": round(row["close"], 4),
                "volume": round(row["volume"], 2),
                "notional": round(row["volume"] * row["close"], 2),
                "stockClose": round(stock_close, 4) if stock_close else None,
                "premium": premium,
                "weekend": weekday >= 5,
                "weekday": weekday,
            }
        )

    latest = out_rows[-1] if out_rows else None
    weekend_rows = [row for row in out_rows if row["weekend"]]
    stock_latest = db.candles(series_id(code))
    stock_last = stock_latest[-1] if stock_latest else None
    premium_now = None
    if latest and stock_last and stock_last["close"]:
        premium_now = round((latest["close"] / stock_last["close"] - 1) * 100, 2)

    oi = context.get("openInterest")
    mark = context.get("markPx")
    return {
        "code": code,
        "name": item["name"],
        "coin": coin,
        "source": perp.SOURCE,
        "rows": out_rows,
        "context": context,
        "summary": {
            "date": latest["date"] if latest else None,
            "close": latest["close"] if latest else None,
            "volume": latest["volume"] if latest else None,
            "notional": latest["notional"] if latest else None,
            "stockClose": stock_last["close"] if stock_last else None,
            "stockDate": stock_last["date"] if stock_last else None,
            "premium": premium_now,
            "weekendBars": len(weekend_rows),
            "count": len(out_rows),
            "first": out_rows[0]["date"] if out_rows else None,
            "last": latest["date"] if latest else None,
            "markPx": mark,
            "oraclePx": context.get("oraclePx"),
            "dayNtlVlm": context.get("dayNtlVlm"),
            "openInterest": oi,
            "openInterestNotional": round(oi * mark, 2) if oi and mark else None,
            "funding": context.get("funding"),
            "premiumToOracle": context.get("premium"),
        },
        "warning": warning,
        "note": (
            "暗盘 = Hyperliquid HIP-3 上的 24/7 永续合约（"
            f"{coin}），按 UTC 自然日连续交易，周末也有 K 线；"
            "偏离 = 暗盘收盘 ÷ 美股收盘 − 1；成交额为 volume × close 的近似值。"
        ),
    }


def darkpool_payload(db: Database, raw_code: str, refresh: bool = False) -> dict:
    """美股场外（暗盘）日数据，并按站点日 K 成交量计算场外占比。

    FINRA Reg SHO 每日场外（TRF/ADF）数据通常于美东 18:00 后发布；这里的
    "暗盘" 是场外成交口径，含 ATS 暗池与其他场外成交，并非单一 ATS。
    """
    info = klines.normalize(raw_code)
    code = info["code"]
    if info["market"] != "US":
        raise ValidationError("暗盘/场外数据目前仅支持美股")
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")

    rows = db.darkpool_rows(code)
    warning = None
    if refresh or not rows:
        try:
            fetched = darkpool.fetch_daily(code)
        except Exception as exc:  # noqa: BLE001 - 有缓存时降级展示缓存
            if not rows:
                raise
            warning = f"暗盘数据刷新失败，展示缓存：{exc}"
        else:
            if fetched:
                db.replace_darkpool(code, fetched, darkpool.SOURCE)
                rows = db.darkpool_rows(code)
            elif not rows:
                warning = "FINRA 暂未返回该标的的场外数据"

    candles = {row["date"]: row for row in db.candles(series_id(code))}
    if candles:
        first_day, last_day = min(candles), max(candles)
        rows = [row for row in rows if first_day <= row["date"] <= last_day]
    rows = rows[-260:]

    out_rows: list[dict] = []
    for row in rows:
        candle = candles.get(row["date"])
        total = row["total_volume"]
        short = row["short_volume"]
        daily_volume = candle["volume"] if candle else None
        off_share = total / daily_volume * 100 if daily_volume else None
        short_ratio = short / total * 100 if total else None
        out_rows.append(
            {
                "date": row["date"],
                "totalVolume": round(total, 2),
                "shortVolume": round(short, 2),
                "shortExemptVolume": round(row["short_exempt_volume"], 2),
                "dailyVolume": round(daily_volume, 2) if daily_volume else None,
                "offShare": round(off_share, 2) if off_share is not None else None,
                "shortRatio": round(short_ratio, 2) if short_ratio is not None else None,
                "updatedAt": row.get("updated_at"),
            }
        )

    latest = out_rows[-1] if out_rows else None
    off_shares = [item["offShare"] for item in out_rows if item["offShare"] is not None]
    short_ratios = [item["shortRatio"] for item in out_rows if item["shortRatio"] is not None]

    def _avg5(values: list[float]) -> float | None:
        tail = values[-5:]
        return round(sum(tail) / len(tail), 2) if tail else None

    return {
        "code": code,
        "name": item["name"],
        "source": darkpool.SOURCE,
        "rows": out_rows,
        "summary": {
            "date": latest["date"] if latest else None,
            "offVolume": latest["totalVolume"] if latest else None,
            "shortVolume": latest["shortVolume"] if latest else None,
            "dailyVolume": latest["dailyVolume"] if latest else None,
            "offShare": latest["offShare"] if latest else None,
            "shortRatio": latest["shortRatio"] if latest else None,
            "avgOffShare5": _avg5(off_shares),
            "avgShortRatio5": _avg5(short_ratios),
            "count": len(out_rows),
            "first": out_rows[0]["date"] if out_rows else None,
            "last": latest["date"] if latest else None,
            "updatedAt": latest.get("updatedAt") if latest else None,
        },
        "warning": warning,
        "note": (
            "FINRA Reg SHO 日频场外(TRF/ADF)口径：包含 ATS 暗池与批发商/其他场外成交，"
            "不等于单一 ATS 暗池；场外占比 = 场外成交量 / 站点日 K 成交量；"
            "短售占比 = 场外卖空成交量 / 场外成交量（含做市商对冲，不等于净空头）。"
        ),
    }


# --------------------------------------------------------------------------- #
# 写入：新增 / 更新 / 删除
# --------------------------------------------------------------------------- #
def _clear_legacy_seed_groups(db: Database) -> int:
    """清掉早期版本自动写入的题材分组。

    只在「恰好这三组、且三只示例标的各在其组」时执行，用户自己建的同名分组不会被误删。
    """
    groups = db.track_groups()
    if len(groups) != len(LEGACY_GROUPS):
        return 0
    if {group["name"] for group in groups} != set(LEGACY_GROUPS):
        return 0
    names_by_id = {group["id"]: group["name"] for group in groups}
    items = {item["code"]: item for item in db.track_items()}
    for code, expected in LEGACY_GROUP_MAP.items():
        item = items.get(code)
        if not item or names_by_id.get(item.get("group_id")) != expected:
            return 0
    for group in groups:
        db.delete_track_group(group["id"])
    return len(groups)


def seed(db: Database) -> int:
    """首次启动写入示例标的（只写数据库，不联网）。

    分组完全由用户自定义，这里不预置任何分组；早期版本写入的题材分组会被清理。
    """
    _clear_legacy_seed_groups(db)
    if db.track_items():
        return 0

    for spec in DEFAULT_ITEMS:
        info = klines.normalize(spec["code"])
        db.upsert_track_item(
            {
                "code": info["code"],
                "name": spec["name"],
                "market": info["market"],
                "currency": info["currency"],
                "board": info["board"],
                "thesis": spec["thesis"],
                "status": "watch",
            }
        )
    return len(DEFAULT_ITEMS)


def add(
    db: Database,
    raw_code: str,
    name: str | None = None,
    group_id: int | None = None,
) -> dict:
    info = klines.normalize(raw_code)
    if db.track_item(info["code"]):
        raise ValidationError(f"{info['code']} 已在跟踪列表中")
    if group_id is not None and not db.track_group(group_id):
        raise ValidationError("分组不存在")

    item_payload = {
        "code": info["code"],
        "name": (name or klines.KNOWN_NAMES.get(info["code"]) or info["code"]).strip(),
        "market": info["market"],
        "currency": info["currency"],
        "board": info["board"],
        "group_id": group_id,
        "status": "watch",
    }

    try:
        data = klines.fetch_daily(info, config.TRACK_KLINE_LIMIT)
        source = data.get("source") or "eastmoney"
        warning = None
    except Exception as exc:  # noqa: BLE001 - 抓取失败按标的类型决定是否兜底
        if not klines.demo_available(info["code"]):
            item = db.upsert_track_item(item_payload)
            return {
                "item": item,
                "source": None,
                "warning": f"行情源不可达（{exc}），已加入列表但暂无日线，稍后点「同步行情」重试。",
                "bars": 0,
            }
        data = klines.demo_daily(info)
        source = "demo"
        warning = f"行情源不可达（{exc}），已用演示日线占位。"

    resolved_name = (name or data.get("name") or item_payload["name"]).strip()
    # 增量合并：首次添加时不覆盖历史，异常行进隔离区
    db.merge_candles(series_id(info["code"]), _rows(data["bars"]), source)
    item_payload["name"] = resolved_name
    item = db.upsert_track_item(item_payload)
    return {"item": item, "source": source, "warning": warning, "bars": len(data["bars"])}


def save_plan(db: Database, payload: dict) -> dict:
    code = klines.normalize(payload.get("code"))["code"]
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")

    merged = dict(item)
    if payload.get("name"):
        merged["name"] = str(payload["name"]).strip()[:40]
    if "thesis" in payload:
        merged["thesis"] = str(payload.get("thesis") or "").strip()[:600]
    for key, label in (
        ("buy_low", "买入区下沿"),
        ("buy_high", "买入区上沿"),
        ("add_price", "加仓价"),
        ("target1", "目标一"),
        ("target2", "目标二"),
        ("stop_price", "止损价"),
        ("plan_position", "计划仓位"),
        ("position_pct", "当前仓位"),
        ("cost", "持仓成本"),
    ):
        if key in payload:
            merged[key] = _number(payload.get(key), label)
    if merged.get("plan_position") is not None:
        merged["plan_position"] = max(0.0, min(100.0, float(merged["plan_position"])))
    if merged.get("position_pct") is not None:
        merged["position_pct"] = max(0.0, min(100.0, float(merged["position_pct"])))
    if payload.get("status"):
        status = str(payload["status"])
        if status not in STATUSES:
            raise ValidationError("status 只能是 watch / hold / closed")
        merged["status"] = status
    if "group_id" in payload:
        raw_group = payload.get("group_id")
        if raw_group in (None, "", 0, "0", "none", "null"):
            merged["group_id"] = None
        else:
            try:
                group_id = int(raw_group)
            except (TypeError, ValueError) as exc:
                raise ValidationError("分组 id 必须是整数") from exc
            if not db.track_group(group_id):
                raise ValidationError("分组不存在")
            merged["group_id"] = group_id
    return db.upsert_track_item(merged)


def save_group(db: Database, payload: dict) -> dict:
    """新建或重命名分组。"""
    name = str(payload.get("name") or "").strip()[:20]
    if not name:
        raise ValidationError("分组名称不能为空")
    groups = db.track_groups()
    raw_id = payload.get("id")
    if raw_id in (None, "", 0, "0"):
        if any(group["name"] == name for group in groups):
            raise ValidationError("分组名称已存在")
        group = db.create_track_group(name)
    else:
        try:
            group_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("分组 id 必须是整数") from exc
        if any(group["name"] == name and group["id"] != group_id for group in groups):
            raise ValidationError("分组名称已存在")
        group = db.rename_track_group(group_id, name)
        if not group:
            raise NotFoundError("分组不存在")
    return {"group": group, "list": list_payload(db)}


def remove_group(db: Database, payload: dict) -> dict:
    try:
        group_id = int(payload.get("id"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("分组 id 必须是整数") from exc
    if not db.delete_track_group(group_id):
        raise NotFoundError("分组不存在")
    return {"removed": group_id, "list": list_payload(db)}


def assign_group(db: Database, payload: dict) -> dict:
    code = klines.normalize(payload.get("code"))["code"]
    if not db.track_item(code):
        raise NotFoundError(f"{code} 不在跟踪列表中")
    raw_group = payload.get("groupId", payload.get("group_id"))
    group_id: int | None = None
    if raw_group not in (None, "", 0, "0", "none", "null"):
        try:
            group_id = int(raw_group)
        except (TypeError, ValueError) as exc:
            raise ValidationError("分组 id 必须是整数") from exc
        if not db.track_group(group_id):
            raise ValidationError("分组不存在")
    db.set_track_item_group(code, group_id)
    return {"code": code, "groupId": group_id, "list": list_payload(db)}


def remove(db: Database, raw_code: str) -> dict:
    code = klines.normalize(raw_code)["code"]
    if not db.delete_track_item(code):
        raise NotFoundError(f"{code} 不在跟踪列表中")
    return {"removed": code}


def draft_plan(db: Database, raw_code: str) -> dict:
    """按当前指标位置生成一份可编辑的计划草案。"""
    code = klines.normalize(raw_code)["code"]
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")
    rows = db.candles(series_id(code))
    if not rows:
        raise ValidationError("该标的还没有日线数据，请先同步行情")

    analysis = _analyze(rows, _wide(item))
    latest = analysis["latest"]
    bars = analysis["bars"]
    price = latest["close"]
    base = latest.get("base") or price
    bbi = latest.get("bbi") or base
    anchor = min(base, bbi)

    recent20 = bars[-20:]
    recent60 = bars[-60:] if len(bars) >= 60 else bars
    high20 = max(bar["high"] for bar in recent20)
    high60 = max(bar["high"] for bar in recent60)
    low20 = min(bar["low"] for bar in recent20)

    buy_low = round(anchor * 0.97, 2)
    buy_high = round(anchor * 1.01, 2)
    if buy_high <= buy_low:
        buy_high = round(buy_low * 1.02, 2)
    target1 = round(max(price * 1.10, high20 * 1.02), 2)
    target2 = round(max(target1 * 1.12, high60 * 1.05), 2)

    return {
        "code": code,
        "buyLow": buy_low,
        "buyHigh": buy_high,
        "addPrice": round(min(base, bbi, low20) * 0.97, 2),
        "target1": target1,
        "target2": target2,
        "stop": round(low20 * 0.97, 2),
        "planPosition": 20,
        "basis": {
            "price": price,
            "base": round(base, 2),
            "bbi": round(bbi, 2),
            "high20": round(high20, 2),
            "low20": round(low20, 2),
        },
    }


# --------------------------------------------------------------------------- #
# 执行记录
# --------------------------------------------------------------------------- #
def add_event(db: Database, payload: dict) -> dict:
    code = klines.normalize(payload.get("code"))["code"]
    item = db.track_item(code)
    if not item:
        raise NotFoundError(f"{code} 不在跟踪列表中")
    action = str(payload.get("action") or "观察").strip()
    if action not in ACTIONS:
        raise ValidationError(f"操作只能是：{' / '.join(ACTIONS)}")
    event_date = str(payload.get("date") or payload.get("event_date") or today_iso())[:10]
    price = _number(payload.get("price"), "成交价")
    shares = _number(payload.get("shares"), "数量")
    note = str(payload.get("note") or "").strip()[:400]
    event = db.add_track_event(
        {
            "code": code,
            "event_date": event_date,
            "action": action,
            "price": price,
            "shares": shares,
            "note": note,
        }
    )
    return event


def remove_event(db: Database, payload: dict) -> dict:
    raw_id = payload.get("id")
    try:
        event_id = int(raw_id)
    except (TypeError, ValueError) as exc:
        raise ValidationError("记录 id 必须是整数") from exc
    if not db.delete_track_event(event_id):
        raise NotFoundError("执行记录不存在")
    return {"removed": event_id}


# --------------------------------------------------------------------------- #
# 行情刷新
# --------------------------------------------------------------------------- #
def _rows(bars: list[dict]) -> list[tuple]:
    return [
        (
            bar["date"],
            float(bar["open"]),
            float(bar["high"]),
            float(bar["low"]),
            float(bar["close"]),
            float(bar.get("volume") or 0.0),
        )
        for bar in bars
    ]


def _refresh_one(db: Database, item: dict) -> dict:
    """刷新单只标的：抓日线 → 落库 → 顺带同步美股暗盘。

    由 refresh() 在线程池里调用。数据库封装是「每次操作独立连接 + 写操作加锁」，
    所以多只标的并发刷新互不干扰。
    """
    info = klines.normalize(item["code"])
    sid = series_id(item["code"])
    existing = db.candles(sid)
    # 失败冷却：上一轮抓取被拒后短时间内不再撞墙，避免被持续限流
    # （一次读取 series_state 即可判断，避免多开一次连接）
    state = db.series_state(sid) or {}
    retry_at = state.get("next_retry_at")
    in_backoff = bool(retry_at) and str(retry_at) > now_iso()
    if in_backoff and existing:
        return {
            "code": item["code"],
            "ok": False,
            "kept": True,
            "skipped": True,
            "source": existing[-1].get("source"),
            "bars": len(existing),
            "last": existing[-1]["date"],
            "error": state.get("last_error") or "上一轮抓取失败，冷却中",
            "retryAt": state.get("next_retry_at"),
        }
    try:
        data = klines.fetch_daily(
            info, config.TRACK_KLINE_LIMIT, timeout=config.TRACK_FETCH_TIMEOUT
        )
        source = data.get("source") or "eastmoney"
        error = None
    except Exception as exc:  # noqa: BLE001
        db.note_series_failure(sid, str(exc))
        if existing:
            return {
                "code": item["code"],
                "ok": False,
                "kept": True,
                "source": existing[-1].get("source"),
                "bars": len(existing),
                "last": existing[-1]["date"],
                "error": str(exc),
            }
        if not klines.demo_available(item["code"]):
            return {
                "code": item["code"],
                "ok": False,
                "kept": False,
                "source": None,
                "bars": 0,
                "last": None,
                "error": str(exc),
            }
        data = klines.demo_daily(info)
        source = "demo"
        error = str(exc)

    # 增量合并而不是整体替换：抓取残缺不会抹掉已落库的历史
    merge = db.merge_candles(sid, _rows(data["bars"]), source)
    if error is None:
        db.note_series_success(
            sid,
            source,
            note=(
                f"新增 {merge['inserted']} / 刷新 {merge['updated']} / "
                f"保留 {merge['kept']} / 隔离 {merge['quarantined']}"
            ),
        )
    resolved_name = (data.get("name") or "").strip()
    if resolved_name and resolved_name != item["name"]:
        db.upsert_track_item({**item, "name": resolved_name})
    darkpool_info = None
    darkpool_error = None
    perp_info = None
    perp_error = None
    if info["market"] == "US":
        try:
            fetched_darkpool = darkpool.fetch_daily(item["code"])
            if fetched_darkpool:
                db.replace_darkpool(item["code"], fetched_darkpool, darkpool.SOURCE)
                darkpool_info = {
                    "bars": len(fetched_darkpool),
                    "last": fetched_darkpool[-1]["date"],
                }
        except Exception as exc:  # noqa: BLE001 - 暗盘失败不影响日 K 同步
            darkpool_error = str(exc)
        try:
            coin = perp.resolve_coin(item["code"])
            if coin:
                fetched_perp = perp.fetch_daily(coin)
                if fetched_perp:
                    db.replace_perp_daily(item["code"], fetched_perp, perp.SOURCE)
                    perp_info = {
                        "coin": coin,
                        "bars": len(fetched_perp),
                        "last": fetched_perp[-1]["date"],
                    }
        except Exception as exc:  # noqa: BLE001 - 暗盘失败不影响日 K 同步
            perp_error = str(exc)
    return {
        "code": item["code"],
        "ok": error is None,
        "source": source,
        "bars": len(data["bars"]),
        "last": data["bars"][-1]["date"] if data["bars"] else None,
        "error": error,
        "merge": merge,
        "darkpool": darkpool_info,
        "darkpoolError": darkpool_error,
        "perp": perp_info,
        "perpError": perp_error,
    }


def refresh(db: Database, raw_code: str | None = None) -> dict:
    """刷新跟踪清单的日线。

    * 并发调用不再排队：上一轮没跑完时直接返回 busy，避免请求在服务端堆成队列；
    * 29 只标的并发抓取，单源超时单独收紧，一只标的慢不会拖垮整批；
    * 刷新状态写进 app_meta，前端据此判断是否还需要自动刷新。
    """
    if not _REFRESH_LOCK.acquire(blocking=False):
        return {
            "results": [],
            "busy": True,
            "message": "已有刷新任务在执行，请稍候",
            "list": list_payload(db),
        }
    started = time.monotonic()
    try:
        targets = (
            [db.track_item(klines.normalize(raw_code)["code"])] if raw_code else db.track_items()
        )
        targets = [item for item in targets if item]
        results: list[dict] = []
        if targets:
            workers = max(1, min(config.TRACK_REFRESH_WORKERS, len(targets)))
            with ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="track-refresh"
            ) as pool:
                futures = [pool.submit(_refresh_one, db, item) for item in targets]
                for target, future in zip(targets, futures):
                    try:
                        results.append(future.result())
                    except Exception as exc:  # noqa: BLE001 - 单只失败不影响整批
                        results.append(
                            {
                                "code": target.get("code"),
                                "ok": False,
                                "kept": False,
                                "error": str(exc),
                            }
                        )
        duration_ms = int((time.monotonic() - started) * 1000)
        failed = [entry for entry in results if not entry.get("ok")]
        _note_refresh_state(
            db,
            {
                "at": now_iso(),
                "ok": not failed,
                "durationMs": duration_ms,
                "count": len(results),
                "failed": len(failed),
                "error": failed[0].get("error") if failed else None,
            },
        )
        return {
            "results": results,
            "busy": False,
            "durationMs": duration_ms,
            "list": list_payload(db),
        }
    finally:
        _REFRESH_LOCK.release()
