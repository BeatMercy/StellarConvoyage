"""数据同步编排器：FRED → 美国财政部 → 纽约联储 的降级链。

同步结果按序列写入 SQLite，真实数据落库后会清除同序列的演示数据；
同时重建派生序列（10Y−2Y 期限利差）。
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime

from .. import config
from ..config import SERIES_BY_ID, SYNC_START_DATE, SYNCABLE_SERIES
from ..db import Database
from ..utils.common import now_iso, parse_iso, today_iso
from ..utils.errors import ConflictError
from . import amv, amv_sync, fred, nyfed, perp, seed, treasury

logger = logging.getLogger("valuemeasure.sync")


class SyncService:
    def __init__(self, database: Database):
        self.db = database
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._state: dict = {
            "running": False,
            "runId": None,
            "startedAt": None,
            "targets": [],
            "progress": 0,
            "message": "",
        }

    # ------------------------------------------------------------------ #
    # 初始化
    # ------------------------------------------------------------------ #
    def bootstrap(self) -> None:
        self.db.init()
        self.ensure_seed()
        self.ensure_amv()
        self.rebuild_derived()
        self.db.set_meta("booted_at", now_iso())
        self.db.set_meta("data_mode", self.data_mode())

    def sync_perp_daily(self) -> dict:
        """同步跟踪清单里美股标的的 24/7 永续（暗盘）过往日 K。

        Hyperliquid 每次返回合约的全部历史，这里全量覆盖写，
        因此本地始终保存「合约上架至今」的完整日 K。
        """
        symbols = [
            item["code"]
            for item in self.db.track_items()
            if str(item.get("market") or "").upper() == "US"
        ]
        if not symbols:
            return {"results": []}
        try:
            outcome = perp.sync_all(self.db, symbols)
        except Exception as exc:  # noqa: BLE001 - 暗盘同步失败不影响主流程
            logger.warning("24/7 暗盘同步失败：%s", exc)
            return {"results": [], "error": str(exc)}
        for entry in outcome["results"]:
            if entry.get("ok"):
                logger.info(
                    "24/7 暗盘 %s 同步 %d 根日 K（%s ~ %s）",
                    entry["symbol"],
                    entry["bars"],
                    entry.get("first"),
                    entry.get("last"),
                )
            else:
                logger.warning("24/7 暗盘 %s 同步失败：%s", entry["symbol"], entry.get("error"))
        return outcome

    def ensure_amv(self) -> None:
        """只补齐缺失的静态 0AMV 数据；保留每日同步与人工校正。"""
        try:
            points = amv.load_points()
            existing = {day for day, _ in self.db.history("AMV")}
            missing = [item for item in points if item[0] not in existing]
            if missing:
                self.db.upsert_many("AMV", missing, "compass_screenshot")
            existing_candles = {item["date"] for item in self.db.candles("AMV")}
            missing_candles = [
                item for item in amv.load_ohlc("screenshot") if item[0] not in existing_candles
            ]
            if missing_candles:
                self.db.upsert_candles("AMV", missing_candles, "compass_screenshot")
            logger.info("0AMV 静态数据补齐：%d 个观测", len(missing))
        except Exception as exc:
            logger.warning("0AMV 截图数据载入失败：%s", exc)
        try:
            model_points = amv.load_model_points()
            existing_model = {day for day, _ in self.db.history("AMV_MODEL")}
            missing_model = [item for item in model_points if item[0] not in existing_model]
            if missing_model:
                self.db.upsert_many("AMV_MODEL", missing_model, "eastmoney_all_a")
            if amv.OHLC_MODEL_PATH.exists():
                existing_model_candles = {item["date"] for item in self.db.candles("AMV_MODEL")}
                missing_model_candles = [
                    item for item in amv.load_ohlc("model") if item[0] not in existing_model_candles
                ]
                if missing_model_candles:
                    self.db.upsert_candles("AMV_MODEL", missing_model_candles, "eastmoney_all_a")
            logger.info("0AMV 全A静态数据补齐：%d 个观测", len(missing_model))
        except Exception as exc:
            logger.warning("0AMV 全A重建数据载入失败：%s", exc)

    def ensure_seed(self) -> list[str]:
        if not config.SEED_ENABLED:
            return []
        missing = [series_id for series_id in SERIES_BY_ID if self.db.count(series_id) == 0]
        if not missing:
            return []
        generated = seed.generate_all()
        seeded: list[str] = []
        for series_id in missing:
            points = generated.get(series_id) or []
            if points:
                self.db.upsert_many(series_id, points, "seed")
                seeded.append(series_id)
        if seeded:
            logger.info("已生成离线演示数据：%s", ", ".join(seeded))
        return seeded

    def rebuild_derived(self) -> int:
        history10 = dict(self.db.history("DGS10"))
        history2 = dict(self.db.history("DGS2"))
        common = sorted(set(history10) & set(history2))
        if not common:
            return 0
        points = [(day, round(history10[day] - history2[day], 4)) for day in common]
        count = self.db.replace_series("T10Y2Y", points, "derived")
        return count

    def data_mode(self) -> str:
        from .status import data_mode

        return data_mode(self.db)

    # ------------------------------------------------------------------ #
    # 同步执行
    # ------------------------------------------------------------------ #
    def start_auto_sync(self) -> None:
        if not config.AUTO_SYNC:
            return
        thread = threading.Thread(target=self._auto_sync_loop, name="vms-auto-sync", daemon=True)
        thread.start()

    def trigger(self, series_ids: list[str] | None = None, trigger: str = "manual") -> dict:
        """异步触发同步，立即返回受理状态；前端轮询 /api/system/sync/status。"""
        if self._run_lock.locked():
            raise ConflictError("已有同步任务正在执行，请稍后再试")
        thread = threading.Thread(
            target=self._guarded_run,
            args=(series_ids, trigger),
            name="vms-sync",
            daemon=True,
        )
        thread.start()
        return {"accepted": True, "trigger": trigger, "startedAt": now_iso()}

    def _guarded_run(self, series_ids: list[str] | None, trigger: str) -> None:
        try:
            self.run(series_ids, trigger=trigger)
        except ConflictError:
            logger.info("同步任务已在运行，忽略重复触发")
        except Exception:  # pragma: no cover - 后台任务容错
            logger.exception("同步任务异常退出")

    def _auto_sync_loop(self) -> None:
        """每日 16:00 后自动同步一次；进程常驻时也会持续检查。"""
        while True:
            try:
                now = datetime.now()
                today = today_iso()
                if now.hour >= 16 and self.db.get_meta("last_auto_sync") != today:
                    self.db.set_meta("last_auto_sync", today)
                    result = self.run(trigger="auto")
                    logger.info("自动同步完成：%s（%s 个点位）", result["status"], result["points"])
            except Exception as exc:  # pragma: no cover - 后台任务容错
                logger.warning("自动同步失败：%s", exc)
            time.sleep(1800)

    def run(self, series_ids: list[str] | None = None, trigger: str = "manual") -> dict:
        targets = self._normalize_targets(series_ids)
        if not self._run_lock.acquire(blocking=False):
            raise ConflictError("已有同步任务正在执行，请稍后再试")
        run_id: int | None = None
        try:
            with self._state_lock:
                self._state.update(
                    {
                        "running": True,
                        "runId": None,
                        "startedAt": now_iso(),
                        "targets": targets,
                        "progress": 5,
                        "message": "正在连接数据源…",
                    }
                )
            run_id = self.db.create_sync_run(trigger, targets)
            with self._state_lock:
                self._state["runId"] = run_id

            fetched, errors, skipped = self._fetch(targets)
            with self._state_lock:
                self._state.update({"progress": 70, "message": "正在写入观测数据…"})

            stored: dict[str, dict] = {}
            for series_id, (source, points) in fetched.items():
                if not points:
                    continue
                if config.PURGE_SEED_ON_SYNC:
                    self.db.purge_source(series_id, "seed")
                count = self.db.upsert_many(series_id, points, source)
                stored[series_id] = {
                    "source": source,
                    "sourceLabel": config.SOURCE_LABELS.get(source, source),
                    "points": count,
                    "first": points[0][0],
                    "last": points[-1][0],
                }
            derived_count = self.rebuild_derived()
            perp_outcome = self.sync_perp_daily()
            # 本轮同步目标里含 0AMV 就刷新右侧选股：
            # 即便 0AMV 当日已同步过，候选日线可能已有新数据，名单需要跟着更新
            if config.SCREENER_AUTO_RIGHT_SIDE and "AMV" in targets:
                self._start_right_side_screener()
            mode = self.data_mode()
            self.db.set_meta("data_mode", mode)
            self.db.set_meta("last_sync_at", now_iso())

            total_points = sum(item["points"] for item in stored.values())
            if len(stored) == len(targets):
                status = "success"
            elif stored:
                status = "partial"
            elif skipped and not errors:
                # 全部目标都只是「不需要写」（例如 0AMV 当日已同步过），不是失败
                status = "skipped"
            else:
                status = "failed"

            missing = [sid for sid in targets if sid not in stored]
            message_parts = [f"更新 {len(stored)}/{len(targets)} 条序列，共 {total_points} 个观测"]
            if missing:
                message_parts.append("未更新：" + "、".join(missing))
            if skipped:
                message_parts.append("；".join(skipped))
            message = "；".join(message_parts)
            detail = {
                "series": stored,
                "missing": missing,
                "errors": errors,
                "skipped": skipped,
                "derived": derived_count,
                "perp": perp_outcome,
                "dataMode": mode,
            }
            self.db.finish_sync_run(
                run_id, status=status, points=total_points, message=message, detail=detail
            )
            with self._state_lock:
                self._state.update({"progress": 100, "message": message})
            logger.info("同步结束 status=%s %s", status, message)
            return {
                "runId": run_id,
                "status": status,
                "trigger": trigger,
                "targets": targets,
                "points": total_points,
                "missing": missing,
                "errors": errors,
                "series": stored,
                "perp": perp_outcome,
                "dataMode": mode,
                "message": message,
            }
        finally:
            with self._state_lock:
                self._state["running"] = False
                self._state["progress"] = 100
            self._run_lock.release()

    def _normalize_targets(self, series_ids: list[str] | None) -> list[str]:
        if not series_ids:
            return list(SYNCABLE_SERIES)
        targets: list[str] = []
        for series_id in series_ids:
            key = str(series_id).strip().upper()
            if key in SYNCABLE_SERIES and key not in targets:
                targets.append(key)
        if not targets:
            from ..utils.errors import ValidationError

            raise ValidationError(
                "未指定有效的同步序列",
                details={"supported": list(SYNCABLE_SERIES)},
            )
        return targets

    def _fetch(
        self, targets: list[str]
    ) -> tuple[dict[str, tuple[str, list[tuple[str, float]]]], list[str], list[str]]:
        """抓取目标序列。返回 (fetched, errors, skipped)。

        skipped 装的是「本来就不用写」的跳过（例如 0AMV 当日已同步过），
        它不是错误，单独列出来避免运行记录被标成失败。
        """
        start = SYNC_START_DATE
        end = date.today()
        fetched: dict[str, tuple[str, list[tuple[str, float]]]] = {}
        errors: list[str] = []
        skipped: list[str] = []

        fred_alive = True
        for series_id in targets:
            definition = SERIES_BY_ID[series_id]
            if not definition.fred or not fred_alive:
                continue
            try:
                points = fred.fetch_series(definition.fred, start)
                fetched[series_id] = ("fred", points)
                logger.info("FRED %s 获取 %d 个观测", definition.fred, len(points))
            except Exception as exc:
                fred_alive = False
                errors.append(f"FRED/{definition.fred}: {exc}")
                logger.warning("FRED 不可用，降级到备用数据源：%s", exc)

        treasury_targets = [
            series_id
            for series_id in targets
            if SERIES_BY_ID[series_id].treasury and series_id not in fetched
        ]
        if treasury_targets:
            try:
                columns = treasury.fetch_years(parse_iso(start), end)
                for series_id in treasury_targets:
                    column = SERIES_BY_ID[series_id].treasury or ""
                    points = columns.get(column, [])
                    if points:
                        fetched[series_id] = ("treasury", points)
                        logger.info("财政部 %s 获取 %d 个观测", column, len(points))
                    else:
                        errors.append(f"美国财政部缺少 {column} 数据")
            except Exception as exc:
                errors.append(f"美国财政部: {exc}")
                logger.warning("财政部数据获取失败：%s", exc)

        if "EFFR" in targets and "EFFR" not in fetched:
            try:
                points = nyfed.fetch_effr(500)
                fetched["EFFR"] = ("nyfed", points)
                logger.info("纽约联储 EFFR 获取 %d 个观测", len(points))
            except Exception as exc:
                errors.append(f"纽约联储: {exc}")
                logger.warning("纽约联储数据获取失败：%s", exc)

        if "AMV" in targets:
            try:
                result = amv_sync.sync_daily(self.db)
                if result.get("skipped"):
                    reason = str(result.get("reason") or "")
                    hint = {
                        "market open": "盘中快照不落库（15:05 收盘后才会写入当日 0AMV）",
                        "already synced": "当日 0AMV 已同步过，无需重复写入",
                    }.get(reason, reason or "未知原因")
                    skipped.append(f"0AMV：{hint}")
                    logger.info("0AMV 同步跳过：%s", hint)
                else:
                    close = result.get("close")
                    if close is not None:
                        source = result.get("source") or "eastmoney_sync"
                        fetched["AMV"] = (source, [(result["date"], float(close))])
                        logger.info(
                            "0AMV 同步 %s：stocks=%s close=%s source=%s",
                            result["date"],
                            result.get("stocks"),
                            close,
                            source,
                        )
                    else:
                        errors.append("0AMV 同步没有返回收盘值")
            except Exception as exc:
                errors.append(f"0AMV 同步: {exc}")
                logger.warning("0AMV 同步失败：%s", exc)

        return fetched, errors, skipped

    def _start_right_side_screener(self) -> None:
        """每日同步后自动跑一次右侧选股（后台线程，不阻塞同步流程）。

        规则固定在 services.screener：短期趋势已上穿长期趋势或差距 ≤ 1%，
        且要求市场整体走强。失败只记日志，不影响同步结果。
        """

        def _task() -> None:
            try:
                from ..services import screener

                outcome = screener.run(self.db, ["right-side"])
                hits = len((outcome.get("results") or {}).get("right-side") or [])
                logger.info(
                    "右侧选股完成：候选 %s 只，命中 %s 只，市场 %s%%",
                    outcome.get("candidates"),
                    hits,
                    outcome.get("marketReturnPct"),
                )
            except Exception as exc:  # pragma: no cover - 后台任务容错
                logger.warning("右侧选股失败：%s", exc)

        threading.Thread(target=_task, name="vms-screener", daemon=True).start()

    # ------------------------------------------------------------------ #
    # 状态
    # ------------------------------------------------------------------ #
    def status(self) -> dict:
        with self._state_lock:
            state = dict(self._state)
        latest = self.db.latest_sync_run()
        state["lastRun"] = _serialize_run(latest) if latest else None
        return state


def _serialize_run(row: dict | None) -> dict | None:
    if not row:
        return None
    import json

    item = dict(row)
    detail = item.get("detail")
    if isinstance(detail, str):
        try:
            item["detail"] = json.loads(detail)
        except json.JSONDecodeError:
            item["detail"] = None
    return item


def latest_runs(database: Database, limit: int = 10) -> list[dict]:
    return [_serialize_run(row) or {} for row in database.recent_sync_runs(limit)]
