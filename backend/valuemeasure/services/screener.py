"""选股服务：按固定规则在全市场筛出三类标的。

三类规则（阈值集中在 config，规则本身固定）：

  1. right-side 右侧：短期趋势(base)已上穿长期趋势(trend)，或两者差距 ≤ 1%（即将上穿）；
     默认要求市场整体走强（流通市值加权的全市场涨跌幅 > 0）。
  2. roi 现金流：ROE ≥ 10%、ROIC > 0、经营现金流连续 3 个报告期为正。
  3. deep-buy 买点：长期趋势仍在短期趋势之上（短期尚未上穿），且近期出现买点信号。

候选池：沪深主板 + 创业板 + 科创板，按当日成交额取前 100 只；三类规则共用同一批日线，
一轮选股只抓一次网络。所有结果落库，可回溯每一次的规则参数与名单。
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta

from .. import config
from ..data import screener_data
from ..db import Database
from ..engine import indicator
from ..utils.common import now_iso

logger = logging.getLogger("valuemeasure.screener")

KINDS = ("right-side", "roi", "deep-buy", "dcbp")
KIND_LABELS = {
    "right-side": "右侧趋势",
    "roi": "ROI 现金流",
    "deep-buy": "趋势买点",
    "dcbp": "DCBP 底部反转",
}
KIND_RULES = {
    "right-side": "短期趋势已上穿长期趋势，或差距 ≤ 1%（即将上穿）",
    "roi": "ROE ≥ 10%、ROIC > 0、经营现金流连续 3 个报告期为正",
    "deep-buy": "长期趋势仍在短期趋势之上，且近期出现买点信号",
    "dcbp": "中证500 + 中证1000 成分股中，今日收盘出现 DCBP 底部反转（动量 0 轴下方拐头 + 底背离）",
}

_RUN_LOCK = threading.Lock()


def _settings() -> indicator.IndicatorSettings:
    return indicator.IndicatorSettings(
        ma_periods=tuple(config.TRACK_MA_PERIODS),
        s1_threshold=config.TRACK_S1_THRESHOLD,
        s2_max_gap=config.TRACK_S2_MAX_GAP,
        buy_window=config.TRACK_BUY_WINDOW,
    )


def _round(value, digits: int = 2):
    try:
        if value is None:
            return None
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# 快照与候选池
# --------------------------------------------------------------------------- #
def _fetch_snapshot(db: Database, refresh: bool) -> tuple[str, list[dict], str]:
    """取全 A 快照：优先复用本地当天快照，否则联网抓并落库。"""
    local = db.latest_stock_snapshot()
    if local and not refresh and local["count"] > 0:
        # 本地快照有没有用（能否挑出候选）交给 _prepare 判定，这里不设阈值
        return local["date"], local["rows"], "local"
    trade_date, raw = screener_data.fetch_universe_snapshot()
    rows: list[dict] = screener_data.snapshot_rows_from_clist(raw)
    if rows:
        db.replace_stock_snapshot(trade_date, rows)
        db.prune_stock_snapshots(30)
    return trade_date, rows, "eastmoney"


def _prepare(
    db: Database, limit: int | None, refresh: bool
) -> tuple[str, list[dict], list[dict], float, str]:
    """准备候选池：本地快照 → 更早的可用快照 → 重新抓一份。"""
    trade_date, rows, source = _fetch_snapshot(db, refresh)
    candidates = screener_data.candidates_from_snapshot(rows, limit=limit)
    if not candidates:
        candidates = screener_data.select_candidates(rows, limit=limit)
    if not candidates and not refresh:
        # 最新快照可能是口径不全的兜底数据：回退到最近一个能用的交易日
        for day in db.stock_snapshot_dates(6):
            if day == trade_date:
                continue
            alt_rows = db.stock_snapshot(day)
            alt = screener_data.candidates_from_snapshot(alt_rows, limit=limit)
            if alt:
                trade_date, rows, source = day, alt_rows, "local"
                candidates = alt
                break
    if not candidates:
        trade_date, raw = screener_data.fetch_universe_snapshot()
        rows = screener_data.snapshot_rows_from_clist(raw)
        candidates = screener_data.candidates_from_snapshot(rows, limit=limit)
        source = "eastmoney"
    market_return = screener_data.market_return_pct(rows)
    return trade_date, rows, candidates, market_return, source


# --------------------------------------------------------------------------- #
# 指标判定
# --------------------------------------------------------------------------- #
def _analyze(candidate: dict, bars: list[dict]) -> dict | None:
    if len(bars) < 130:
        return None
    return indicator.analyze(
        bars, _settings(), wide=screener_data.is_wide_board(candidate["code"])
    )


def _right_side_state(analysis: dict) -> dict:
    """右侧：短期趋势与长期趋势的相对位置 + 最近一次金叉。"""
    bars = analysis.get("bars") or []
    if not bars:
        return {"ok": False, "reason": "无日线"}
    last = bars[-1]
    base = last.get("base")
    trend = last.get("trend")
    if base is None or trend is None or not trend:
        return {"ok": False, "reason": "长期趋势均线不足"}
    distance_pct = (base / trend - 1.0) * 100.0
    cross_index = None
    for index in range(len(bars) - 1, 0, -1):
        prev_base = bars[index - 1].get("base")
        prev_trend = bars[index - 1].get("trend")
        cur_base = bars[index].get("base")
        cur_trend = bars[index].get("trend")
        if None in (prev_base, prev_trend, cur_base, cur_trend):
            continue
        if prev_base <= prev_trend and cur_base > cur_trend:
            cross_index = index
            break
    days_since = (len(bars) - 1 - cross_index) if cross_index is not None else None
    crossed = base > trend
    near = abs(distance_pct) <= config.SCREENER_RIGHT_BAND * 100.0
    fresh_cross = days_since is not None and days_since <= config.SCREENER_CROSS_WINDOW
    return {
        "ok": bool(near or (crossed and fresh_cross)),
        "crossed": crossed,
        "freshCross": fresh_cross,
        "near": near,
        "distancePct": _round(distance_pct, 2),
        "daysSinceCross": days_since,
        "crossDate": bars[cross_index]["date"] if cross_index is not None else None,
    }


def _deep_buy_state(analysis: dict) -> dict:
    """买点：长期趋势在上、短期趋势在下，且近期出现买点信号。"""
    bars = analysis.get("bars") or []
    if not bars:
        return {"ok": False, "reason": "无日线"}
    last = bars[-1]
    base = last.get("base")
    trend = last.get("trend")
    if base is None or trend is None:
        return {"ok": False, "reason": "趋势均线不足"}
    below_trend = trend > base
    lookback = int(config.SCREENER_BUY_LOOKBACK)
    floor = len(bars) - lookback - 1
    hits = [
        signal
        for signal in (analysis.get("signals") or [])
        if signal.get("kind") in {"buy", "probe", "add"} and int(signal.get("index", -1)) >= floor
    ]
    latest = hits[-1] if hits else None
    days_since = (len(bars) - 1 - int(latest["index"])) if latest else None
    return {
        "ok": bool(below_trend and latest is not None),
        "belowTrend": below_trend,
        "signal": latest,
        "daysSinceSignal": days_since,
        "signalKind": (latest or {}).get("kind"),
        "signalLabel": (latest or {}).get("label"),
        "signalDate": (latest or {}).get("date"),
    }


def _reports_from_cache(rows: list[dict]) -> list[dict]:
    """本地 stock_fundamentals 行 -> 与接口一致的财务结构。"""
    reports: list[dict] = []
    for row in rows:
        reports.append(
            {
                "reportDate": str(row.get("report_date") or "")[:10],
                "reportName": str(row.get("report_name") or ""),
                "roe": row.get("roe"),
                "roic": row.get("roic"),
                "cashflowPerShare": row.get("cashflow_per_share"),
                "netCashOperate": row.get("net_cash_operate"),
                "netProfit": row.get("net_profit"),
                "revenue": row.get("revenue"),
                "grossMargin": row.get("gross_margin"),
                "debtRatio": row.get("debt_ratio"),
            }
        )
    return reports


def _reports_fresh(reports: list[dict]) -> bool:
    """缓存的财务报告是否够新（够三期且最新报告期在半年内）。"""
    if len(reports) < int(config.SCREENER_CASHFLOW_PERIODS):
        return False
    latest = str(reports[0].get("reportDate") or "")
    if len(latest) < 10:
        return False
    return latest >= (date.today() - timedelta(days=200)).isoformat()


def _roi_state(reports: list[dict]) -> dict:
    """ROI：ROE 门槛 + ROIC 为正 + 经营现金流连续为正。"""
    if not reports:
        return {"ok": False, "reason": "无财务数据"}
    latest = reports[0]
    roe = latest.get("roe")
    roic = latest.get("roic")
    window = reports[: int(config.SCREENER_CASHFLOW_PERIODS)]
    positive = sum(
        1
        for report in window
        if report.get("netCashOperate") is not None and float(report["netCashOperate"]) > 0
    )
    reasons: list[str] = []
    if roe is None:
        reasons.append("ROE 缺失")
    elif roe < config.SCREENER_ROE_MIN:
        reasons.append(f"ROE {roe:.1f}% < {config.SCREENER_ROE_MIN:.0f}%")
    if roic is None:
        reasons.append("ROIC 缺失")
    elif roic <= config.SCREENER_ROIC_MIN:
        reasons.append(f"ROIC {roic:.1f}% ≤ {config.SCREENER_ROIC_MIN:.0f}%")
    if positive < int(config.SCREENER_CASHFLOW_PERIODS):
        reasons.append(
            f"经营现金流连续 {positive}/{config.SCREENER_CASHFLOW_PERIODS} 期为正"
        )
    return {
        "ok": not reasons,
        "roe": roe,
        "roic": roic,
        "cashflowPeriods": positive,
        "reportDate": latest.get("reportDate"),
        "reason": "；".join(reasons) or "ROE / ROIC / 现金流全部达标",
    }


# --------------------------------------------------------------------------- #
# 三类规则
# --------------------------------------------------------------------------- #
def _base_row(candidate: dict, analysis: dict | None) -> dict:
    row = {
        "code": candidate["code"],
        "name": candidate.get("name") or candidate["code"],
        "market": candidate.get("market"),
        "board": candidate.get("board"),
        "close": candidate.get("close"),
        "changePct": candidate.get("changePct"),
        "amount": candidate.get("amount"),
        "turnover": candidate.get("turnover"),
        "floatCap": candidate.get("floatCap"),
        "return60": candidate.get("return60"),
        "roe": candidate.get("roe"),
        "tags": [],
    }
    if analysis:
        last = analysis.get("latest") or {}
        row["base"] = last.get("base")
        row["trend"] = last.get("trend")
        row["j"] = last.get("j")
        row["close"] = last.get("close") or row["close"]
    return row


# 只有真实行情源可以用于选股判定：demo 演示序列不能参与趋势与信号计算
REAL_BAR_SOURCES = {"eastmoney", "tencent"}


def _real_bars(db: Database, code: str) -> list[dict]:
    """取本地日线并剔除演示数据。"""
    return [
        row
        for row in db.candles(f"STK:{code}")
        if str(row.get("source") or "") in REAL_BAR_SOURCES
    ]


def _load_bars(
    db: Database, candidates: list[dict], trade_date: str, refresh: bool
) -> dict[str, dict]:
    """候选日线：本地缓存优先，只补缺失或过期的那几只。

    抓到的日线顺手落库（STK:<代码>），这样同一批标的第二天不需要再抓，
    也不会因为行情源限流导致整轮选股为空；抓不到时退回本地历史。
    """
    cached: dict[str, dict] = {}
    pending: list[str] = []
    for candidate in candidates:
        code = candidate["code"]
        local = _real_bars(db, code)
        if not refresh and local and len(local) >= 130 and local[-1]["date"] >= trade_date:
            cached[code] = {"code": code, "bars": local, "source": "local"}
        else:
            pending.append(code)

    if pending:
        fetched = screener_data.fetch_bars_batch(pending, config.SCREENER_KLINE_LIMIT)
        for code in pending:
            payload = fetched.get(code) or {}
            bars = payload.get("bars") or []
            if bars:
                source = payload.get("source") or "eastmoney"
                if source in REAL_BAR_SOURCES:
                    rows = [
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
                    db.merge_candles(f"STK:{code}", rows, source)
                    bars = _real_bars(db, code) or bars
                cached[code] = {"code": code, "bars": bars, "source": source}
                continue
            local = _real_bars(db, code)
            if len(local) >= 130:
                cached[code] = {"code": code, "bars": local, "source": "local"}
            else:
                logger.warning("候选 %s 日线不可用：%s", code, payload.get("error"))

    return cached


def _right_side_rows(
    candidates: list[dict],
    analyses: dict[str, dict],
    market_return: float,
) -> list[dict]:
    rows: list[dict] = []
    market_up = market_return > 0
    for candidate in candidates:
        analysis = analyses.get(candidate["code"])
        if not analysis:
            continue
        state = _right_side_state(analysis)
        if not state.get("ok"):
            continue
        row = _base_row(candidate, analysis)
        row["distancePct"] = state.get("distancePct")
        tags: list[str] = []
        if state.get("freshCross"):
            tags.append(f"金叉 {state['daysSinceCross']} 日")
        if state.get("near"):
            tags.append("临界上穿")
        tags.append("市场向上" if market_up else "市场未走强")
        row["tags"] = tags
        row["reason"] = (
            f"短期趋势 {row.get('base')} / 长期趋势 {row.get('trend')}"
            f"（差距 {state.get('distancePct')}%）"
        )
        # 排序：差距越小越靠前，其次 60 日涨幅
        row["score"] = round(
            (100.0 - min(abs(float(state.get("distancePct") or 0.0)), 100.0)) * 2.0
            + float(candidate.get("return60") or 0.0),
            2,
        )
        rows.append(row)
    rows.sort(key=lambda item: item.get("score") or 0.0, reverse=True)
    return rows


def _deep_buy_rows(candidates: list[dict], analyses: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    for candidate in candidates:
        analysis = analyses.get(candidate["code"])
        if not analysis:
            continue
        state = _deep_buy_state(analysis)
        if not state.get("ok"):
            continue
        row = _base_row(candidate, analysis)
        tags = ["长期趋势在上"]
        if state.get("signalKind") == "buy":
            tags.append("J<0 买点")
        elif state.get("signalKind") == "probe":
            tags.append("临界买点")
        elif state.get("signalKind") == "add":
            tags.append("超B 加仓")
        row["tags"] = tags
        row["reason"] = (
            f"{state.get('signalLabel')}（{state.get('signalDate')}），"
            f"短期趋势 {row.get('base')} 仍在长期趋势 {row.get('trend')} 之下"
        )
        row["score"] = round(
            100.0 - float(state.get("daysSinceSignal") or 0) * 5.0
            + float(candidate.get("return60") or 0.0) * 0.2,
            2,
        )
        rows.append(row)
    rows.sort(key=lambda item: item.get("score") or 0.0, reverse=True)
    return rows


def _roi_rows(
    candidates: list[dict],
    analyses: dict[str, dict],
    fundamentals: dict[str, list[dict]],
) -> list[dict]:
    rows: list[dict] = []
    for candidate in candidates:
        reports = fundamentals.get(candidate["code"]) or []
        state = _roi_state(reports)
        if not state.get("ok"):
            continue
        analysis = analyses.get(candidate["code"])
        row = _base_row(candidate, analysis)
        row["roe"] = state.get("roe")
        row["roic"] = state.get("roic")
        row["cashflowPeriods"] = state.get("cashflowPeriods")
        row["tags"] = [
            f"ROE {state.get('roe'):.1f}%" if state.get("roe") is not None else "ROE 未知",
            f"ROIC {state.get('roic'):.1f}%" if state.get("roic") is not None else "ROIC 未知",
            f"现金流连续 {state.get('cashflowPeriods')} 期为正",
        ]
        row["reason"] = (
            f"报告期 {state.get('reportDate')}：ROE {state.get('roe')}%、"
            f"ROIC {state.get('roic')}%、经营现金流连续 {state.get('cashflowPeriods')} 期为正"
        )
        row["score"] = round(float(state.get("roe") or 0.0) * 2.0, 2)
        rows.append(row)
    rows.sort(key=lambda item: item.get("score") or 0.0, reverse=True)
    return rows


# --------------------------------------------------------------------------- #
# DCBP 底部反转（指数成分股）
# --------------------------------------------------------------------------- #
def _expected_trade_date(now: datetime | None = None) -> str:
    """判断「本地日线够不够新」用的期望交易日：收盘后算今天，否则退回上一个工作日。"""
    moment = now or datetime.now()
    day = moment.date()
    if moment.hour < 15:
        day = day - timedelta(days=1)
    while day.weekday() >= 5:
        day = day - timedelta(days=1)
    return day.isoformat()


def _index_candidates() -> tuple[list[dict], str]:
    """中证500 + 中证1000 成分股候选池：去重、剔除 ST / 退市整理。"""
    picked: dict[str, dict] = {}
    labels: list[str] = []
    for index_code in config.SCREENER_DCBP_INDICES:
        label = config.SCREENER_DCBP_INDEX_LABELS.get(index_code, index_code)
        try:
            rows = screener_data.fetch_index_constituents(index_code)
        except Exception as exc:  # noqa: BLE001 - 单个指数失败不影响另一个
            logger.warning("指数 %s 成分股获取失败：%s", index_code, exc)
            continue
        if not rows:
            continue
        labels.append(label)
        for row in rows:
            code = str(row.get("code") or "")
            name = str(row.get("name") or "")
            if not code or code in picked:
                continue
            if "ST" in name.upper() or "退" in name:
                continue
            picked[code] = {
                "code": code,
                "name": name,
                "market": screener_data.market_of(code),
                "board": screener_data.board_of(code),
                "index": label,
            }
    return list(picked.values()), "+".join(labels)


def _dcbp_rows(candidates: list[dict], analyses: dict[str, dict], require_div: bool) -> list[dict]:
    """今日收盘出现 DCBP 底部反转信号的标的；按拐头前的动量深度排序（越深越靠前）。"""
    rows: list[dict] = []
    for candidate in candidates:
        analysis = analyses.get(candidate["code"])
        if not analysis:
            continue
        bars = analysis.get("bars") or []
        if len(bars) < 2:
            continue
        last, previous = bars[-1], bars[-2]
        hit = bool(last.get("dcbpDiv") if require_div else last.get("dcbpAll"))
        if not hit:
            continue
        row = _base_row(candidate, analysis)
        if row.get("changePct") is None and previous.get("close"):
            row["changePct"] = _round(
                (float(last["close"]) / float(previous["close"]) - 1.0) * 100.0, 2
            )
        dc = last.get("dc")
        depth = previous.get("dc")
        dc_text = f"{dc:+.3f}" if isinstance(dc, (int, float)) else "—"
        depth_text = f"{depth:+.3f}" if isinstance(depth, (int, float)) else "—"
        row["tags"] = ["底部反转", "底背离" if require_div else "未要求背离", f"DC {dc_text}"]
        row["reason"] = f"{last['date']} 收盘：动量自 {depth_text} 拐头至 {dc_text}（0 轴下方）"
        row["score"] = _round(-float(depth or 0.0) * 100.0, 2)
        rows.append(row)
    rows.sort(key=lambda item: item.get("score") or 0.0, reverse=True)
    return rows


def _run_dcbp(db: Database, refresh: bool) -> dict:
    """DCBP 底部反转：中证500 + 中证1000 成分股里，今日收盘出信号的标的。"""
    candidates, universe = _index_candidates()
    if not candidates:
        raise ValueError("指数成分股为空：新浪成分页不可用")
    expected = _expected_trade_date()
    bars_map = _load_bars(db, candidates, expected, refresh)
    analyses: dict[str, dict] = {}
    for candidate in candidates:
        payload = bars_map.get(candidate["code"]) or {}
        analysis = _analyze(candidate, payload.get("bars") or [])
        if analysis:
            analyses[candidate["code"]] = analysis
    as_of = max(
        (analysis["bars"][-1]["date"] for analysis in analyses.values() if analysis.get("bars")),
        default=expected,
    )
    degraded = len(analyses) < max(1, int(len(candidates) * 0.5))
    require_div = bool(config.SCREENER_DCBP_REQUIRE_DIV)
    payload = _dcbp_rows(candidates, analyses, require_div)
    params = {
        "rule": KIND_RULES["dcbp"],
        "universe": universe,
        "indices": list(config.SCREENER_DCBP_INDICES),
        "requireDivergence": require_div,
        "candidateLimit": len(candidates),
        "klineLimit": config.SCREENER_KLINE_LIMIT,
    }
    run_id = db.create_screener_run("dcbp", params, as_of=as_of)
    db.save_screener_results(run_id, "dcbp", payload)
    status = "degraded" if degraded else "success"
    message = f"{universe} 成分 {len(candidates)} 只，今日出信号 {len(payload)} 只"
    if degraded:
        message = (
            f"日线只取到 {len(analyses)}/{len(candidates)} 只"
            "（行情源限流或不可达），本轮名单可能不完整"
        )
    db.finish_screener_run(
        run_id,
        status,
        {
            "candidates": len(candidates),
            "hits": len(payload),
            "analysed": len(analyses),
            "universe": universe,
        },
        message,
    )
    logger.info("DCBP 选股完成：%s", message)
    return {
        "asOf": as_of,
        "candidates": len(candidates),
        "analysed": len(analyses),
        "degraded": degraded,
        "results": {"dcbp": payload},
    }


# --------------------------------------------------------------------------- #
# 运行入口
# --------------------------------------------------------------------------- #
def run(
    db: Database,
    kinds: list[str] | None = None,
    limit: int | None = None,
    refresh: bool = False,
) -> dict:
    """跑一轮选股：抓快照 → 候选池 → 日线 → 规则 → 落库。

    dcbp 走另一条候选池（中证500 + 中证1000 成分股），与全 A 快照那三类互不影响；
    同一轮里同时点名两类时，两条流程各跑一次，结果合并返回。
    """
    targets = [kind for kind in (kinds or list(KINDS)) if kind in KINDS]
    if not targets:
        from ..utils.errors import ValidationError

        raise ValidationError("未知的选股类型", details={"supported": list(KINDS)})
    if not _RUN_LOCK.acquire(blocking=False):
        from ..utils.errors import ConflictError

        raise ConflictError("已有选股任务正在执行，请稍后再试")
    try:
        started = datetime.now()
        dcbp_meta: dict = {}
        snapshot_targets = [kind for kind in targets if kind != "dcbp"]
        if "dcbp" in targets:
            dcbp_meta = _run_dcbp(db, refresh)
        if not snapshot_targets:
            return {
                "asOf": dcbp_meta.get("asOf"),
                "source": "index",
                "marketReturnPct": None,
                "candidates": dcbp_meta.get("candidates", 0),
                "analysed": dcbp_meta.get("analysed", 0),
                "degraded": dcbp_meta.get("degraded", False),
                "rules": {kind: KIND_RULES[kind] for kind in targets},
                "results": dcbp_meta.get("results", {}),
                "elapsedSeconds": round((datetime.now() - started).total_seconds(), 1),
                "finishedAt": now_iso(),
            }
        trade_date, rows, candidates, market_return, source = _prepare(db, limit, refresh)
        if not candidates:
            raise ValueError("候选池为空：快照不可用或流动性门槛过高")

        bars_map = _load_bars(db, candidates, trade_date, refresh)
        analyses: dict[str, dict] = {}
        for candidate in candidates:
            payload = bars_map.get(candidate["code"]) or {}
            analysis = _analyze(candidate, payload.get("bars") or [])
            if analysis:
                analyses[candidate["code"]] = analysis

        # 日线只取到少数几只 = 行情源在限流：这轮名单不完整，要显式标出来
        degraded = len(analyses) < max(1, int(len(candidates) * 0.5))

        fundamentals: dict[str, list[dict]] = {}
        if "roi" in snapshot_targets:
            # 本地缓存优先：只补没有或过期的那些，避免每轮都打财务接口
            pending_fundamentals: list[str] = []
            for candidate in candidates:
                code = candidate["code"]
                cached = _reports_from_cache(db.stock_fundamentals(code))
                if _reports_fresh(cached):
                    fundamentals[code] = cached
                else:
                    pending_fundamentals.append(code)
            if pending_fundamentals:
                raw = screener_data.fetch_financials_batch(pending_fundamentals)
                for code in pending_fundamentals:
                    reports = raw.get(code) or []
                    if reports:
                        db.upsert_stock_fundamentals(code, reports)
                        fundamentals[code] = reports
                    else:
                        fallback = _reports_from_cache(db.stock_fundamentals(code))
                        if fallback:
                            fundamentals[code] = fallback

        results: dict[str, list[dict]] = {}
        for kind in snapshot_targets:
            if kind == "right-side":
                payload = _right_side_rows(candidates, analyses, market_return)
            elif kind == "roi":
                payload = _roi_rows(candidates, analyses, fundamentals)
            else:
                payload = _deep_buy_rows(candidates, analyses)

            if kind == "right-side" and config.SCREENER_REQUIRE_UP_MARKET and market_return <= 0:
                payload = []

            params = {
                "rule": KIND_RULES[kind],
                "boards": list(config.SCREENER_BOARDS),
                "candidateLimit": int(limit or config.SCREENER_CANDIDATE_LIMIT),
                "minAmount": config.SCREENER_MIN_AMOUNT,
                "rightBand": config.SCREENER_RIGHT_BAND,
                "crossWindow": config.SCREENER_CROSS_WINDOW,
                "roeMin": config.SCREENER_ROE_MIN,
                "roicMin": config.SCREENER_ROIC_MIN,
                "cashflowPeriods": config.SCREENER_CASHFLOW_PERIODS,
                "buyLookback": config.SCREENER_BUY_LOOKBACK,
                "requireUpMarket": config.SCREENER_REQUIRE_UP_MARKET,
            }
            run_id = db.create_screener_run(kind, params, as_of=trade_date)
            db.save_screener_results(run_id, kind, payload)
            status = "success"
            message = f"候选 {len(candidates)} 只，命中 {len(payload)} 只"
            if degraded:
                status = "degraded"
                message = (
                    f"日线只取到 {len(analyses)}/{len(candidates)} 只"
                    "（行情源限流或不可达），本轮名单可能不完整"
                )
            elif kind == "right-side" and config.SCREENER_REQUIRE_UP_MARKET and market_return <= 0:
                relaxed = _right_side_rows(candidates, analyses, 1.0)
                message = (
                    f"市场整体未走强（{market_return:.2f}%），本次不产生右侧名单"
                    f"；若忽略市场方向，可放宽到 {len(relaxed)} 只"
                )
            db.finish_screener_run(
                run_id,
                status,
                {
                    "candidates": len(candidates),
                    "hits": len(payload),
                    "marketReturnPct": _round(market_return, 2),
                    "analysed": len(analyses),
                },
                message,
            )
            results[kind] = payload

        if dcbp_meta:
            results.update(dcbp_meta.get("results") or {})

        return {
            "asOf": trade_date,
            "source": source,
            "marketReturnPct": _round(market_return, 2),
            "candidates": len(candidates),
            "analysed": len(analyses),
            "degraded": degraded,
            "rules": {kind: KIND_RULES[kind] for kind in targets},
            "results": results,
            "elapsedSeconds": round((datetime.now() - started).total_seconds(), 1),
            "finishedAt": now_iso(),
        }
    finally:
        _RUN_LOCK.release()


def results(db: Database, kind: str, limit: int = 60) -> dict:
    """读取最近一次某类选股的结果（只读本地库）。"""
    if kind not in KINDS:
        from ..utils.errors import ValidationError

        raise ValidationError("未知的选股类型", details={"supported": list(KINDS)})
    run = db.latest_screener_run(kind)
    rows = db.latest_screener_results(kind, limit)
    return {
        "kind": kind,
        "label": KIND_LABELS.get(kind, kind),
        "rule": KIND_RULES.get(kind, ""),
        "run": run,
        "results": rows,
        "count": len(rows),
    }


def status(db: Database) -> dict:
    """选股状态：各类最近一次运行 + 规则阈值 + DCBP 定时计划。"""
    # scheduler 模块尚未入库，缺失时降级为空计划，不让状态接口整个 500
    try:
        from .scheduler import schedule_status
    except ImportError:  # pragma: no cover - 模块缺失时的降级分支
        def schedule_status(_db: Database) -> dict:
            return {"available": False}

    return {
        "kinds": [
            {"kind": kind, "label": KIND_LABELS[kind], "rule": KIND_RULES[kind]}
            for kind in KINDS
        ],
        "runs": db.screener_status(),
        "settings": {
            "boards": list(config.SCREENER_BOARDS),
            "candidateLimit": config.SCREENER_CANDIDATE_LIMIT,
            "minAmount": config.SCREENER_MIN_AMOUNT,
            "rightBand": config.SCREENER_RIGHT_BAND,
            "crossWindow": config.SCREENER_CROSS_WINDOW,
            "requireUpMarket": config.SCREENER_REQUIRE_UP_MARKET,
            "roeMin": config.SCREENER_ROE_MIN,
            "roicMin": config.SCREENER_ROIC_MIN,
            "cashflowPeriods": config.SCREENER_CASHFLOW_PERIODS,
            "buyLookback": config.SCREENER_BUY_LOOKBACK,
            "autoRightSide": config.SCREENER_AUTO_RIGHT_SIDE,
            "dcbpIndices": list(config.SCREENER_DCBP_INDICES),
            "dcbpIndexLabels": dict(config.SCREENER_DCBP_INDEX_LABELS),
            "dcbpRequireDiv": config.SCREENER_DCBP_REQUIRE_DIV,
        },
        "dcbpSchedule": schedule_status(db),
        "snapshotDates": db.stock_snapshot_dates(10),
    }
