"""REST API 路由定义。"""

from __future__ import annotations

import csv
import io
import time
from dataclasses import dataclass
from datetime import date, timedelta

from .. import config
from ..config import (
    APP_NAME,
    APP_TITLE,
    APP_VERSION,
    DATA_MODE_LABELS,
    MWI_NORMALIZERS,
    MWI_WEIGHTS,
    REFERENCE_MODEL,
    SERIES_BY_ID,
    SERIES_COLORS,
    SHOCK_LADDER,
    SOURCE_LABELS,
)
from ..data import intraday, stocks
from ..data.status import coverage_summary, data_mode, series_status
from ..data.sync import SyncService, latest_runs
from ..db import Database
from ..engine import valuation, watermark, zone_forecast
from ..engine.valuation import Assumptions
from ..services import backtest, lessons, market, screener, tasks, track
from ..utils.common import now_iso, today_iso
from ..utils.errors import ValidationError
from ..web import Request, Response, Router

AMV_SOURCES = {
    "compass": {
        "seriesId": "AMV",
        "label": "指南针 / 日更",
        "source": "compass_screenshot",
        "description": "指南针 0AMV 截图 211 日 + 东财/腾讯全 A 每日同步 + 实际快照校正。",
    },
    "model": {
        "seriesId": "AMV_MODEL",
        "label": "全 A 重建",
        "source": "eastmoney_all_a",
        "description": "东财全 A 股活跃筹码池重建，2010-01-04 ~ 2026-11-16。",
    },
}


@dataclass
class AppContext:
    db: Database
    sync: SyncService
    started_at: float
    started_iso: str


def _aligned_history(db: Database, series_ids: list[str], start: str) -> dict:
    histories = {series_id: dict(db.history(series_id, start)) for series_id in series_ids}
    dates: list[str] = sorted({day for history in histories.values() for day in history})
    series_payloads = []
    for series_id in series_ids:
        definition = SERIES_BY_ID[series_id]
        carry: float | None = None
        values: list[float | None] = []
        for day in dates:
            if day in histories[series_id]:
                carry = histories[series_id][day]
            values.append(carry)
        latest = db.latest(series_id)
        series_payloads.append(
            {
                "id": series_id,
                "name": definition.name,
                "shortName": definition.short_name,
                "unit": definition.unit,
                "category": definition.category,
                "color": SERIES_COLORS.get(series_id, "#dcdede"),
                "source": latest["source"] if latest else "none",
                "sourceLabel": SOURCE_LABELS.get(latest["source"], "未接入") if latest else "未接入",
                "values": values,
            }
        )
    return {"start": start, "end": dates[-1] if dates else start, "dates": dates, "series": series_payloads}


def _parse_series_ids(request: Request) -> list[str]:
    requested = request.q_list("series")
    if not requested:
        return ["DGS10", "DGS30", "DGS2", "EFFR"]
    series_ids: list[str] = []
    for raw in requested:
        key = raw.upper()
        if key not in SERIES_BY_ID:
            raise ValidationError(
                f"未知序列 {raw}", details={"supported": list(SERIES_BY_ID)}
            )
        if key not in series_ids:
            series_ids.append(key)
    return series_ids


def _as_float(request: Request, key: str, default: float) -> float:
    raw = request.q(key)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValidationError(f"参数 {key} 必须为数字") from exc


def create_router(context: AppContext) -> Router:
    router = Router()
    db = context.db
    sync = context.sync
    task_runner = tasks.TaskRunner(db, sync)

    # ------------------------------------------------------------------ #
    # 系统
    # ------------------------------------------------------------------ #
    def health(request: Request) -> dict:
        return {
            "status": "ok",
            "app": APP_NAME,
            "version": APP_VERSION,
            "uptimeSeconds": round(time.monotonic() - context.started_at, 1),
            "time": now_iso(),
        }

    def system_info(request: Request) -> dict:
        mode = data_mode(db)
        return {
            "app": {
                "name": APP_NAME,
                "title": APP_TITLE,
                "version": APP_VERSION,
                "description": "利率预期对市场公司估值水位映射跟踪系统",
            },
            "server": {
                "host": config.HOST,
                "port": config.PORT,
                "startedAt": context.started_iso,
                "frontendBuilt": (config.FRONTEND_DIST / "index.html").exists(),
            },
            "data": {
                "mode": mode,
                "modeLabel": DATA_MODE_LABELS.get(mode, mode),
                "syncStart": config.SYNC_START_DATE,
                "coverage": coverage_summary(db),
                "series": series_status(db),
                "lastSyncAt": db.get_meta("last_sync_at"),
                "autoSync": config.AUTO_SYNC,
            },
            "sync": sync.status(),
            "syncRuns": latest_runs(db, 8),
        }

    def sync_status(request: Request) -> dict:
        return sync.status()

    def sync_trigger(request: Request) -> dict:
        payload = request.json
        raw_series = payload.get("series")
        series_ids = None
        if raw_series is not None:
            if not isinstance(raw_series, list):
                raise ValidationError("series 必须为数组")
            series_ids = [str(item) for item in raw_series]
        trigger = str(payload.get("trigger") or "manual")
        wait = (request.q("wait") or "").lower() in {"1", "true", "yes"}
        if wait:
            result = sync.run(series_ids, trigger=trigger)
            return {"accepted": True, "synchronous": True, "result": result}
        return sync.trigger(series_ids, trigger=trigger)

    def sync_runs(request: Request) -> dict:
        return {"runs": latest_runs(db, request.q_int("limit", 10, 1, 50))}

    # ------------------------------------------------------------------ #
    # 行情
    # ------------------------------------------------------------------ #
    def rates_latest(request: Request) -> dict:
        latest = db.latest("DGS10")
        return {
            "asOf": latest["date"] if latest else None,
            "series": series_status(db),
        }

    def rates_series(request: Request) -> dict:
        mode = data_mode(db)
        return {
            "mode": mode,
            "modeLabel": DATA_MODE_LABELS.get(mode, mode),
            "series": series_status(db),
            "coverage": coverage_summary(db),
        }

    def rates_history(request: Request) -> dict:
        series_ids = _parse_series_ids(request)
        days = request.q_int("days", 730, 30, 10000)
        start = (date.today() - timedelta(days=days)).isoformat()
        aligned = _aligned_history(db, series_ids, start)
        aligned["days"] = days
        aligned["mode"] = data_mode(db)
        return aligned

    def rates_export(request: Request) -> Response:
        series_ids = _parse_series_ids(request)
        days = request.q_int("days", 730, 30, 10000)
        start = (date.today() - timedelta(days=days)).isoformat()
        aligned = _aligned_history(db, series_ids, start)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["date", *[SERIES_BY_ID[item].short_name for item in series_ids]])
        for index, day in enumerate(aligned["dates"]):
            writer.writerow(
                [day, *["" if s["values"][index] is None else s["values"][index] for s in aligned["series"]]]
            )
        filename = f"valuemeasure-rates-{today_iso()}.csv"
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ------------------------------------------------------------------ #
    # 活跃市值 0AMV
    # ------------------------------------------------------------------ #
    def _amv_source(request: Request) -> tuple[str, dict]:
        key = (request.q("source") or "compass").strip()
        meta = AMV_SOURCES.get(key)
        if not meta:
            raise ValidationError("source 必须是 compass 或 model")
        return key, meta

    def _amv_items(source_id: str) -> list[dict]:
        rows = db.candles(source_id)
        items = []
        previous = None
        for row in rows:
            close = row["close"]
            change = close - previous if previous is not None else None
            change_pct = (change / previous * 100) if previous and change is not None else None
            amplitude_pct = ((row["high"] - row["low"]) / previous * 100) if previous else None
            intraday_pct = ((close / row["open"] - 1) * 100) if row["open"] else None
            items.append(
                {
                    "date": row["date"],
                    "open": round(row["open"], 2),
                    "high": round(row["high"], 2),
                    "low": round(row["low"], 2),
                    "close": round(close, 2),
                    "change": round(change, 2) if change is not None else None,
                    "changePct": round(change_pct, 2) if change_pct is not None else None,
                    "intradayPct": round(intraday_pct, 2) if intraday_pct is not None else None,
                    "amplitudePct": round(amplitude_pct, 2) if amplitude_pct is not None else None,
                    "direction": "up" if close >= row["open"] else "down",
                    "source": row["source"],
                }
            )
            previous = close
        return items

    def amv_sources(request: Request) -> dict:
        sources = []
        for key, meta in AMV_SOURCES.items():
            items = _amv_items(meta["seriesId"])
            if not items:
                continue
            sources.append(
                {
                    "id": key,
                    "seriesId": meta["seriesId"],
                    "label": meta["label"],
                    "source": meta["source"],
                    "sourceLabel": (
                        "指南针实际快照"
                        if items[-1].get("source") == "manual_snapshot"
                        else "腾讯全A同步"
                        if items[-1].get("source") == "tencent_sync"
                        else "东财全A同步"
                        if items[-1].get("source") == "eastmoney_sync"
                        else "指南针截图 + 东财同步"
                        if key == "compass"
                        else SOURCE_LABELS.get(meta["source"], meta["source"])
                    ),
                    "description": meta["description"],
                    "count": len(items),
                    "first": items[0]["date"] if items else None,
                    "last": items[-1]["date"] if items else None,
                    "latest": items[-1] if items else None,
                }
            )
        return {"sources": sources}

    def amv_kline(request: Request) -> dict:
        key, meta = _amv_source(request)
        start = (request.q("start") or "").strip() or None
        end = (request.q("end") or "").strip() or None
        limit = request.q_int("limit", 0, 0, 5000)
        items = _amv_items(meta["seriesId"])
        if start:
            items = [item for item in items if item["date"] >= start]
        if end:
            items = [item for item in items if item["date"] <= end]
        if limit and len(items) > limit:
            items = items[-limit:]
        return {
            "source": key,
            "seriesId": meta["seriesId"],
            "label": meta["label"],
            "sourceLabel": SOURCE_LABELS.get(meta["source"], meta["source"]),
            "unit": "点",
            "count": len(items),
            "first": items[0]["date"] if items else None,
            "last": items[-1]["date"] if items else None,
            "items": items,
        }

    def amv_latest(request: Request) -> dict:
        key, meta = _amv_source(request)
        items = _amv_items(meta["seriesId"])
        if not items:
            raise ValidationError("没有可用的 0AMV 数据")
        latest = items[-1]
        latest_source = latest.get("source") or meta["source"]
        return {
            **latest,
            "source": key,
            "seriesId": meta["seriesId"],
            "label": meta["label"],
            "sourceLabel": SOURCE_LABELS.get(latest_source, latest_source),
            "unit": "点",
        }

    def amv_export(request: Request) -> Response:
        key, meta = _amv_source(request)
        items = _amv_items(meta["seriesId"])
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["date", "open", "high", "low", "close", "change", "change_pct", "intraday_pct", "amplitude_pct"])
        for item in items:
            writer.writerow(
                [
                    item["date"],
                    item["open"],
                    item["high"],
                    item["low"],
                    item["close"],
                    "" if item["change"] is None else item["change"],
                    "" if item["changePct"] is None else item["changePct"],
                    "" if item["intradayPct"] is None else item["intradayPct"],
                    "" if item["amplitudePct"] is None else item["amplitudePct"],
                ]
            )
        filename = f"valuemeasure-amv-{key}-{today_iso()}.csv"
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ------------------------------------------------------------------ #
    # 估值大盘
    # ------------------------------------------------------------------ #
    def market_snapshot(request: Request) -> dict:
        return market.build_snapshot(db)

    def market_regime(request: Request) -> dict:
        from ..engine import regime as regime_engine

        rate_change = _as_float(request, "rateChangeBp", 0.0)
        earnings_change = _as_float(request, "earningsChange", 0.0)
        return regime_engine.classify(
            rate_change_bp=rate_change, earnings_change=earnings_change
        )

    def theory(request: Request) -> dict:
        latest = db.latest("DGS10")
        rate = latest["value"] / 100.0 if latest else 0.0425
        current_zone = watermark.zone_for_rate(rate)
        reference = market.reference_block(rate)
        return {
            "currentRate": rate,
            "currentZone": watermark.zone_payload(current_zone, rate),
            "currentImpactPct": watermark.impact_per_25bp(rate),
            "currentDcfImpactPct": reference["impact25UpPct"],
            "currentMultiple": reference["multiple"],
            "zones": watermark.water_level_table(),
            "waterLevels": market.water_levels(rate),
            "thresholds": {
                "zones": [zone.upper for zone in watermark.ZONES if zone.upper is not None],
            },
            "mwi": {
                "weights": dict(MWI_WEIGHTS),
                "normalizers": dict(MWI_NORMALIZERS),
                "levels": [{"upper": upper, "label": label, "tone": tone} for upper, label, tone in watermark.MWI_LEVELS],
            },
            "referenceModel": dict(REFERENCE_MODEL),
            "shockLadder": list(SHOCK_LADDER),
            "formulas": [
                {
                    "id": "perpetuity",
                    "title": "永续年金",
                    "expression": "V = CF / r",
                    "note": "最基础的估值水位关系：分母利率决定估值中枢。",
                },
                {
                    "id": "gordon",
                    "title": "戈登增长",
                    "expression": "V = CF₁ / (r − g)",
                    "note": "引入长期增长 g 后，净贴现率变为 r − g，增长可对冲部分利率压力。",
                },
                {
                    "id": "elasticity",
                    "title": "边际敏感度",
                    "expression": "ΔV/V ≈ −Δr / (r − g)",
                    "note": "估值对利率的敏感度与利率的平方成反比；低利率环境下 25bp 冲击被放大。",
                },
                {
                    "id": "duration",
                    "title": "有效久期",
                    "expression": "D = −(V₊ − V₋) / (2 · V · Δy)",
                    "note": "对整条利率路径做 ±25bp 中心差分，衡量组合的利率风险敞口。",
                },
                {
                    "id": "mwi",
                    "title": "综合水位指数",
                    "expression": "MWI = ω₁(r/r_max) − ω₂(g/g_max) + ω₃(rp/rp_max)",
                    "note": "标准化后映射到 0~100：高读数代表高压紧缩水位。",
                },
            ],
        }

    # ------------------------------------------------------------------ #
    # 估值观测场
    # ------------------------------------------------------------------ #
    def valuation_defaults(request: Request) -> dict:
        return market.build_defaults(db)

    def valuation_presets(request: Request) -> dict:
        return {"presets": valuation.get_presets()}

    def valuation_evaluate(request: Request) -> dict:
        payload = request.json
        assumptions = Assumptions.from_payload(payload)
        compare_raw = payload.get("compareTargetRate")
        compare_target: float | None = None
        if compare_raw is not None and compare_raw != "":
            try:
                compare_target = float(compare_raw)
            except (TypeError, ValueError) as exc:
                raise ValidationError("对比情景目标利率必须为数字") from exc
        shock_raw = payload.get("shockBp", 25)
        try:
            shock_bp = float(shock_raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError("冲击幅度必须为数字") from exc
        result = valuation.evaluate(
            assumptions, compare_target_rate=compare_target, shock_bp=shock_bp
        )

        latest = db.latest("DGS10")
        market_rate = latest["value"] / 100.0 if latest else assumptions.base_rate
        zone = watermark.zone_for_rate(market_rate)
        result["market"] = {
            "rate": market_rate,
            "date": latest["date"] if latest else None,
            "zone": watermark.zone_payload(zone, market_rate),
            "impactPer25bpPct": watermark.impact_per_25bp(market_rate),
            "dataMode": data_mode(db),
        }
        result["dataAsOf"] = latest["date"] if latest else None
        return result

    # ------------------------------------------------------------------ #
    # A 股公司
    # ------------------------------------------------------------------ #
    def stock_search(request: Request) -> dict:
        query = (request.q("q") or "").strip()
        if not query:
            raise ValidationError("请输入股票代码或名称")
        return {"query": query, "results": stocks.search_stocks(query)}

    def stock_financials(request: Request) -> dict:
        code = (request.q("code") or "").strip()
        if not code:
            raise ValidationError("请输入股票代码，例如 600519")
        company = stocks.fetch_company(code)
        payload = dict(company)
        payload["suggested"] = dict(company.get("suggested") or {})
        latest = db.latest("DGS10")
        base_rate = latest["value"] / 100.0 if latest else 0.0425
        payload["suggested"].update(
            {
                "baseRate": round(base_rate, 4),
                "targetRate": round(max(0.001, base_rate - 0.01), 4),
                "compareTargetRate": round(max(0.001, base_rate - 0.02), 4),
                "pathShape": "linear",
            }
        )
        payload["marketRate"] = base_rate
        payload["marketRateDate"] = latest["date"] if latest else None
        payload["dataMode"] = data_mode(db)
        return payload

    # ------------------------------------------------------------------ #
    # 长期跟踪
    # ------------------------------------------------------------------ #
    def track_require_code(request: Request) -> str:
        code = (request.q("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code 参数")
        return code

    def track_list(request: Request) -> dict:
        return track.list_payload(db)

    def track_detail(request: Request) -> dict:
        source = (request.q("source") or "stock").strip().lower()
        return track.detail_with_source(
            db,
            track_require_code(request),
            request.q_int("limit", 260, 60, 520),
            source=source,
        )

    def track_darkpool(request: Request) -> dict:
        return track.darkpool_payload(db, track_require_code(request))

    def track_darkpool_refresh(request: Request) -> dict:
        payload = request.json
        code = str(payload.get("code") or request.q("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code")
        return track.darkpool_payload(db, code, refresh=True)

    def track_perp(request: Request) -> dict:
        return track.perp_payload(db, track_require_code(request))

    def track_perp_refresh(request: Request) -> dict:
        payload = request.json
        code = str(payload.get("code") or request.q("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code")
        return track.perp_payload(db, code, refresh=True)

    def track_perp_export(request: Request) -> Response:
        payload = track.perp_payload(db, track_require_code(request))
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "notional",
                "stock_close",
                "premium_pct",
                "weekend",
            ]
        )
        for row in payload["rows"]:
            writer.writerow(
                [
                    row["date"],
                    row["open"],
                    row["high"],
                    row["low"],
                    row["close"],
                    row["volume"],
                    row["notional"],
                    "" if row["stockClose"] is None else row["stockClose"],
                    "" if row["premium"] is None else row["premium"],
                    "yes" if row["weekend"] else "no",
                ]
            )
        filename = f"valuemeasure-perp-{payload['coin'].replace(':', '-')}-{today_iso()}.csv"
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def track_darkpool_export(request: Request) -> Response:
        payload = track.darkpool_payload(db, track_require_code(request))
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "date",
                "off_volume",
                "short_volume",
                "short_exempt_volume",
                "off_share_pct",
                "short_ratio_pct",
                "daily_volume",
            ]
        )
        for row in payload["rows"]:
            writer.writerow(
                [
                    row["date"],
                    row["totalVolume"],
                    row["shortVolume"],
                    row["shortExemptVolume"],
                    "" if row["offShare"] is None else row["offShare"],
                    "" if row["shortRatio"] is None else row["shortRatio"],
                    "" if row["dailyVolume"] is None else row["dailyVolume"],
                ]
            )
        filename = f"valuemeasure-offexchange-{payload['code']}-{today_iso()}.csv"
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def track_draft(request: Request) -> dict:
        return track.draft_plan(db, track_require_code(request))

    def track_add(request: Request) -> dict:
        payload = request.json
        code = str(payload.get("code") or "").strip()
        if not code:
            raise ValidationError("请输入股票代码")
        raw_group = payload.get("groupId", payload.get("group_id"))
        group_id = None
        if raw_group not in (None, "", 0, "0"):
            try:
                group_id = int(raw_group)
            except (TypeError, ValueError) as exc:
                raise ValidationError("分组 id 必须是整数") from exc
        result = track.add(db, code, payload.get("name"), group_id)
        result["list"] = track.list_payload(db)
        return result

    def track_save(request: Request) -> dict:
        payload = request.json
        if not str(payload.get("code") or "").strip():
            raise ValidationError("缺少 code")
        item = track.save_plan(db, payload)
        return {"item": item, "list": track.list_payload(db)}

    def track_remove(request: Request) -> dict:
        payload = request.json
        code = str(payload.get("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code")
        result = track.remove(db, code)
        result["list"] = track.list_payload(db)
        return result

    def track_refresh(request: Request) -> dict:
        payload = request.json
        code = str(payload.get("code") or request.q("code") or "").strip() or None
        return track.refresh(db, code)

    def track_event_add(request: Request) -> dict:
        payload = request.json
        event = track.add_event(db, payload)
        return {"event": event, "events": db.track_events(event.get("code"))}

    def track_event_remove(request: Request) -> dict:
        return track.remove_event(db, request.json)

    # ------------------------------------------------------------------ #
    # 交易前必看 · 经验总结
    # ------------------------------------------------------------------ #
    def lessons_list(request: Request) -> dict:
        return lessons.list_payload()

    def lessons_case(request: Request) -> dict:
        case_id = (request.q("id") or "").strip()
        if not case_id:
            raise ValidationError("缺少案例 id")
        return lessons.case_payload(case_id)

    def track_group_save(request: Request) -> dict:
        return track.save_group(db, request.json)

    def track_group_remove(request: Request) -> dict:
        return track.remove_group(db, request.json)

    def track_group_assign(request: Request) -> dict:
        return track.assign_group(db, request.json)

    # ------------------------------------------------------------------ #
    # 分时博弈（分时做 T 回看 / 重播）
    # ------------------------------------------------------------------ #
    def intraday_watchlist(request: Request) -> dict:
        return track.watchlist(db)

    def intraday_series(request: Request) -> dict:
        code = (request.q("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code 参数")
        return intraday.fetch_series(code, request.q_int("days", 5, 1, 5), db=db)

    def intraday_forecast(request: Request) -> dict:
        """买入区间锚定的分时做 T 价格预测。

        把买卖计划里的「下一次买入区间」当成价格锚，给出三档触发价、
        今日触及概率与预计时点，以及扣费后的做 T 净空间。
        """
        code = (request.q("code") or "").strip()
        if not code:
            raise ValidationError("缺少 code 参数")
        day = (request.q("date") or "").strip()
        days = request.q_int("days", 5, 1, 5)
        plan = track.plan_for(db, code)
        payload = intraday.fetch_series(code, days, db=db)
        session = None
        for item in payload.get("sessions") or []:
            if not day or item.get("date") == day:
                session = item
                break
        if session is None:
            return {
                "code": code,
                "date": day,
                "plan": plan,
                "forecast": None,
                "reason": "没有这一天的分时数据",
            }
        forecast = zone_forecast.compute_zone_forecast(session.get("bars") or [], plan)
        return {
            "code": code,
            "date": session.get("date"),
            "preClose": session.get("preClose"),
            "plan": plan,
            "forecast": {
                "reason": forecast.get("reason"),
                "levels": forecast.get("plan"),
                "series": forecast.get("series"),
                "firstTouch": forecast.get("firstTouch"),
                "summary": forecast.get("summary"),
            },
        }

    def intraday_sync(request: Request) -> dict:
        """把在线源最近几天的分时落库，累积出可回看的历史。"""
        payload = request.json or {}
        codes = payload.get("codes")
        if codes is not None and not isinstance(codes, list):
            raise ValidationError("codes 必须是数组")
        return intraday.sync_local(db, [str(code) for code in codes] if codes else None)

    def intraday_history(request: Request) -> dict:
        """本地已落库的分时历史：哪些标的、哪些交易日可以直接回看。"""
        coverage = db.intraday_local_coverage()
        sessions = []
        for series, dates in coverage.items():
            code = series.split(":")[-1]
            for day in dates:
                sessions.append({"code": code, "date": day})
        sessions.sort(key=lambda item: (item["date"], item["code"]), reverse=True)
        return {"sessions": sessions, "dates": sorted({item["date"] for item in sessions}, reverse=True)}

    # ------------------------------------------------------------------ #
    # 回测（长期跟踪策略）
    # ------------------------------------------------------------------ #
    def _signed_pct_field(payload: dict, key: str, default: float) -> float:
        """读取带符号的百分比配置项：正数 = 加仓，负数 = 减仓。"""
        raw = payload.get(key)
        if raw is None or raw == "":
            return float(default)
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{key} 必须是数字") from exc
        if not -100 <= value <= 100:
            raise ValidationError(f"{key} 必须在 -100 ~ 100 之间")
        return value

    def backtest_watchlist(request: Request) -> dict:
        """回测可选标的清单：跟踪列表 + 每只标的本地日线的实际覆盖区间。

        覆盖区间用来提示「这段时间真的有数据」，避免选了区间却全是空跑。
        """
        items = []
        for item in db.track_items():
            coverage = db.candle_coverage(track.series_id(item["code"]))
            items.append(
                {
                    "code": item["code"],
                    "name": item.get("name") or item["code"],
                    "market": item.get("market"),
                    "board": item.get("board"),
                    "firstDate": coverage.get("firstDate"),
                    "lastDate": coverage.get("lastDate"),
                    "bars": int(coverage.get("rows") or 0),
                }
            )
        spans = [
            (entry["firstDate"], entry["lastDate"])
            for entry in items
            if entry["firstDate"] and entry["lastDate"]
        ]
        return {
            "items": items,
            "coverage": {
                "firstDate": min(span[0] for span in spans) if spans else None,
                "lastDate": max(span[1] for span in spans) if spans else None,
            },
        }

    def backtest_runs(request: Request) -> dict:
        """回测留档列表：参数 + 结论 + 数据指纹，用于复现核对。"""
        limit = request.q_int("limit", 20, 1, 100)
        return {"runs": db.recent_backtest_runs(limit)}

    def storage_status(request: Request) -> dict:
        """数据存储体检：各标的覆盖区间 / 最后成功 / 最后错误 / 冷却时间，
        以及被隔离的异常行。"""
        states = []
        for state in db.series_states():
            states.append(
                {
                    "seriesId": state.get("series_id"),
                    "source": state.get("source"),
                    "rows": int(state.get("rows") or 0),
                    "firstDate": state.get("first_date"),
                    "lastDate": state.get("last_date"),
                    "lastSuccessAt": state.get("last_success_at"),
                    "lastAttemptAt": state.get("last_attempt_at"),
                    "lastError": state.get("last_error"),
                    "nextRetryAt": state.get("next_retry_at"),
                    "failCount": int(state.get("fail_count") or 0),
                    "status": state.get("status"),
                    "note": state.get("note"),
                }
            )
        quarantine = db.recent_quarantine(50)
        return {
            "series": states,
            "quarantine": quarantine,
            "quarantineCount": len(quarantine),
            "backtestRuns": db.recent_backtest_runs(10),
        }

    def backtest_run(request: Request) -> dict:
        payload = request.json
        codes = payload.get("codes")
        if codes is not None and not isinstance(codes, list):
            raise ValidationError("codes 必须是数组")
        try:
            params = backtest.BacktestParams(
                initial_capital=float(payload.get("initialCapital") or 100_000),
                position_pct=float(payload.get("positionPct") or 20),
                execution=str(payload.get("execution") or "close"),
                cost_bps=float(payload.get("costBps", 5)),
                use_zone_entry=bool(payload.get("useZoneEntry")),
                min_bars=int(payload.get("minBars") or 60),
                start_date=payload.get("startDate"),
                end_date=payload.get("endDate"),
                trend_filter=bool(payload.get("trendFilter", True)),
                s1_pct=_signed_pct_field(payload, "s1Pct", -100),
                b1_pct=_signed_pct_field(payload, "b1Pct", 50),
                add_pct=_signed_pct_field(payload, "addPct", 100),
                reduce_pct=_signed_pct_field(payload, "reducePct", -50),
                use_trend_cross=bool(payload.get("useTrendCross", True)),
                cross_down_pct=_signed_pct_field(payload, "crossDownPct", -20),
                cross_up_pct=_signed_pct_field(payload, "crossUpPct", 20),
                cross_basis=str(payload.get("crossBasis") or "base"),
            )
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"回测参数不合法：{exc}") from exc
        return backtest.run(db, [str(code) for code in codes] if codes else None, params)

    # ------------------------------------------------------------------ #
    # K 线长期归档（文件档案）
    # ------------------------------------------------------------------ #
    def _archive_series_id(request: Request) -> str:
        """归档序列标识：支持 600519 或 STK:600519 两种写法。"""
        raw = (request.q("series") or request.q("code") or "").strip()
        if not raw:
            raise ValidationError("缺少 series 参数")
        if ":" in raw:
            return raw
        if raw.isdigit() and len(raw) == 6:
            return f"STK:{raw}"
        return raw

    def archive_status(request: Request) -> dict:
        """归档库整体状态：目录、序列数、根数、占用空间。"""
        payload = dict(db.archive_status())
        payload["backfilledAt"] = db.get_meta("archive_backfilled_at")
        payload["directory"] = str(config.KLINE_ARCHIVE_DIR)
        return payload

    def archive_series(request: Request) -> dict:
        """归档里的全部序列及覆盖度。"""
        items = db.archive_series()
        return {"series": items, "count": len(items)}

    def archive_stats(request: Request) -> dict:
        """单个序列的年度统计与总体统计。"""
        series_id = _archive_series_id(request)
        year = (request.q("year") or "").strip() or None
        payload = db.archive_stats(series_id, year)
        if not payload.get("rows"):
            raise ValidationError(f"{series_id} 还没有归档数据")
        payload["label"] = series_id
        return payload

    def archive_bars(request: Request) -> dict:
        """归档里的原始 K 线（按区间 / 条数截取）。"""
        series_id = _archive_series_id(request)
        start = (request.q("start") or "").strip() or None
        end = (request.q("end") or "").strip() or None
        limit = request.q_int("limit", 260, 1, 5000)
        rows = db.archive_candles(series_id, start, end)
        total = len(rows)
        if limit and total > limit:
            rows = rows[-limit:]
        return {
            "seriesId": series_id,
            "rows": rows,
            "count": len(rows),
            "total": total,
            "start": rows[0]["date"] if rows else None,
            "end": rows[-1]["date"] if rows else None,
        }

    def archive_export(request: Request) -> Response:
        """导出某个序列的全部归档 K 线。"""
        series_id = _archive_series_id(request)
        text = db.archive_candles(series_id)
        if not text:
            raise ValidationError(f"{series_id} 还没有归档数据")
        payload = db.archive_export_csv(series_id)
        filename = f"kline-archive-{series_id.replace(':', '-')}.csv"
        return Response(
            payload.encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def archive_backfill(request: Request) -> dict:
        """把 SQLite 里的 K 线补进归档目录（幂等，可重复执行）。"""
        return db.backfill_archive()

    # ------------------------------------------------------------------ #
    # 任务管理
    # ------------------------------------------------------------------ #
    def tasks_status(request: Request) -> dict:
        """任务清单：每个后台任务的排期、运行状态与最近一次结果。"""
        return tasks.status(db, sync, task_runner)

    def tasks_run(request: Request) -> dict:
        """手动触发一个任务（选股在后台线程跑，前端轮询 /api/tasks）。"""
        payload = request.json or {}
        key = str(payload.get("key") or "").strip()
        return task_runner.run(key)

    # ------------------------------------------------------------------ #
    # 选股（全市场筛选）
    # ------------------------------------------------------------------ #
    def screener_status(request: Request) -> dict:
        """选股规则阈值 + 各类最近一次运行情况。"""
        return screener.status(db)

    def screener_results(request: Request) -> dict:
        """读取最近一次某类选股的结果（只读本地库，不联网）。"""
        kind = (request.q("kind") or "right-side").strip().lower()
        limit = request.q_int("limit", 60, 1, 300)
        return screener.results(db, kind, limit)

    def screener_run(request: Request) -> dict:
        """手动跑一轮选股：抓快照 → 候选池 → 日线 → 三类规则。"""
        payload = request.json or {}
        raw = payload.get("kind")
        kinds: list[str] | None = None
        if raw:
            items = raw if isinstance(raw, list) else [raw]
            kinds = [str(item).strip().lower() for item in items if str(item).strip()]
        raw_limit = payload.get("limit")
        limit = None
        if raw_limit not in (None, "", 0):
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError) as exc:
                raise ValidationError("limit 必须是数字") from exc
        return screener.run(
            db,
            kinds,
            limit,
            bool(payload.get("refresh")),
        )

    def screener_export(request: Request) -> Response:
        """导出最近一次选股结果为 CSV。"""
        kind = (request.q("kind") or "right-side").strip().lower()
        payload = screener.results(db, kind, 300)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "排名",
                "代码",
                "名称",
                "板块",
                "收盘",
                "涨跌幅%",
                "成交额",
                "60日涨幅%",
                "ROE%",
                "ROIC%",
                "现金流连续期数",
                "短期趋势",
                "长期趋势",
                "J值",
                "距长期趋势%",
                "标签",
                "说明",
            ]
        )
        for index, row in enumerate(payload["results"], start=1):
            writer.writerow(
                [
                    index,
                    row.get("code"),
                    row.get("name"),
                    row.get("board"),
                    row.get("close"),
                    row.get("change_pct"),
                    row.get("amount"),
                    row.get("return60"),
                    row.get("roe"),
                    row.get("roic"),
                    row.get("cashflow_periods"),
                    row.get("base"),
                    row.get("trend"),
                    row.get("j"),
                    row.get("distance_pct"),
                    " / ".join(row.get("tags") or []),
                    row.get("reason"),
                ]
            )
        filename = f"valuemeasure-screener-{kind}-{today_iso()}.csv"
        return Response(
            buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ------------------------------------------------------------------ #
    # 路由注册
    # ------------------------------------------------------------------ #
    router.get("/api/health", health)
    router.get("/api/system/info", system_info)
    router.get("/api/system/sync/status", sync_status)
    router.post("/api/system/sync", sync_trigger)
    router.get("/api/system/sync/runs", sync_runs)

    router.get("/api/rates/latest", rates_latest)
    router.get("/api/rates/series", rates_series)
    router.get("/api/rates/history", rates_history)
    router.get("/api/rates/export", rates_export)

    router.get("/api/amv/sources", amv_sources)
    router.get("/api/amv/kline", amv_kline)
    router.get("/api/amv/latest", amv_latest)
    router.get("/api/amv/export.csv", amv_export)

    router.get("/api/stocks/search", stock_search)
    router.get("/api/stocks/financials", stock_financials)

    router.post("/api/backtest", backtest_run)
    router.get("/api/backtest/runs", backtest_runs)
    router.get("/api/backtest/watchlist", backtest_watchlist)
    router.get("/api/data/storage", storage_status)

    router.get("/api/intraday/watchlist", intraday_watchlist)
    router.get("/api/intraday/series", intraday_series)
    router.get("/api/intraday/history", intraday_history)
    router.get("/api/intraday/forecast", intraday_forecast)
    router.post("/api/intraday/sync", intraday_sync)

    router.get("/api/archive/status", archive_status)
    router.get("/api/archive/series", archive_series)
    router.get("/api/archive/stats", archive_stats)
    router.get("/api/archive/bars", archive_bars)
    router.get("/api/archive/export.csv", archive_export)
    router.post("/api/archive/backfill", archive_backfill)

    router.get("/api/tasks", tasks_status)
    router.post("/api/tasks/run", tasks_run)
    router.get("/api/screener/status", screener_status)
    router.get("/api/screener/results", screener_results)
    router.post("/api/screener/run", screener_run)
    router.get("/api/screener/export.csv", screener_export)

    router.get("/api/track/list", track_list)
    router.get("/api/track/detail", track_detail)
    router.get("/api/track/darkpool", track_darkpool)
    router.post("/api/track/darkpool/refresh", track_darkpool_refresh)
    router.get("/api/track/perp", track_perp)
    router.post("/api/track/perp/refresh", track_perp_refresh)
    router.get("/api/track/perp/export.csv", track_perp_export)
    router.get("/api/track/darkpool/export.csv", track_darkpool_export)
    router.get("/api/track/draft", track_draft)
    router.post("/api/track/add", track_add)
    router.post("/api/track/save", track_save)
    router.post("/api/track/remove", track_remove)
    router.post("/api/track/refresh", track_refresh)
    router.post("/api/track/event", track_event_add)
    router.post("/api/track/event/remove", track_event_remove)

    router.get("/api/lessons", lessons_list)
    router.get("/api/lessons/case", lessons_case)
    router.post("/api/track/group/save", track_group_save)
    router.post("/api/track/group/remove", track_group_remove)
    router.post("/api/track/group/assign", track_group_assign)

    router.get("/api/market/snapshot", market_snapshot)
    router.get("/api/market/regime", market_regime)
    router.get("/api/theory", theory)

    router.get("/api/valuation/defaults", valuation_defaults)
    router.get("/api/valuation/presets", valuation_presets)
    router.post("/api/valuation/evaluate", valuation_evaluate)

    return router
