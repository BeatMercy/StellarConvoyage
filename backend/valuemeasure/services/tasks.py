"""任务管理：后台会跑的任务集中成一览，并提供手动触发入口。

任务分两组：

  * 数据同步：行情同步（每日 16:00 自动，可手动触发）
  * 选股：四类规则。其中「右侧趋势」随 0AMV 同步后自动跑，
    其余（ROI 现金流 / 趋势买点 / DCBP 底部反转）只在任务管理里手动触发。

选股任务跑完的名单会落库，并作为长期跟踪里的动态分组展示。
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from ..db import Database
from ..utils.common import now_iso
from ..utils.errors import ConflictError, ValidationError
from . import screener

logger = logging.getLogger("valuemeasure.tasks")

SYNC_HOUR = 16

TASKS: list[dict] = [
    {
        "key": "market-sync",
        "label": "行情同步",
        "group": "数据同步",
        "kind": "sync",
        "schedule": f"每日 {SYNC_HOUR}:00 自动",
        "auto": True,
        "description": "FRED → 美国财政部 → 纽约联储 → 0AMV 全A 收盘；重建 10Y−2Y 期限利差并刷新暗盘日K",
    },
    {
        "key": "screener-right-side",
        "label": "右侧趋势选股",
        "group": "选股",
        "kind": "screener",
        "screenerKind": "right-side",
        "groupKey": "screener:right-side",
        "schedule": "每日 0AMV 同步完成后自动",
        "auto": True,
        "description": "短期趋势已上穿长期趋势，或差距 ≤ 1%（即将上穿），且要求市场整体走强",
    },
    {
        "key": "screener-roi",
        "label": "ROI 现金流选股",
        "group": "选股",
        "kind": "screener",
        "screenerKind": "roi",
        "groupKey": "screener:roi",
        "schedule": "仅手动",
        "auto": False,
        "description": "ROE ≥ 10%、ROIC > 0、经营现金流连续 3 个报告期为正",
    },
    {
        "key": "screener-deep-buy",
        "label": "趋势买点选股",
        "group": "选股",
        "kind": "screener",
        "screenerKind": "deep-buy",
        "groupKey": "screener:deep-buy",
        "schedule": "仅手动",
        "auto": False,
        "description": "长期趋势仍在短期趋势之上，且近期出现买点信号",
    },
    {
        "key": "screener-dcbp",
        "label": "DCBP 底部反转选股",
        "group": "选股",
        "kind": "screener",
        "screenerKind": "dcbp",
        "groupKey": "screener:dcbp",
        "schedule": "仅手动",
        "auto": False,
        "description": "中证500 + 中证1000 成分股中，今日收盘出现 DCBP 底部反转（动量 0 轴下方拐头 + 底背离）",
    },
]

TASK_BY_KEY = {task["key"]: task for task in TASKS}


def _next_run_at(hour: int, now: datetime | None = None) -> datetime:
    """下一次「每日 hour 点」的时刻。"""
    moment = now or datetime.now()
    today = moment.replace(hour=hour, minute=0, second=0, microsecond=0)
    return today if moment < today else today + timedelta(days=1)


class TaskRunner:
    """手动触发的执行器：选股在后台线程跑，状态放内存供前端轮询。"""

    def __init__(self, db: Database, sync_service=None):
        self.db = db
        self.sync = sync_service
        self._lock = threading.Lock()
        self._states: dict[str, dict] = {}

    def _state(self, key: str) -> dict:
        with self._lock:
            return self._states.setdefault(
                key,
                {"running": False, "startedAt": None, "finishedAt": None, "message": "", "error": None},
            )

    def state(self, key: str) -> dict:
        return dict(self._state(key))

    def is_running(self, key: str) -> bool:
        return bool(self._state(key).get("running"))

    def run(self, key: str) -> dict:
        task = TASK_BY_KEY.get(str(key or ""))
        if task is None:
            raise ValidationError("未知任务", details={"supported": list(TASK_BY_KEY)})
        if self.is_running(task["key"]):
            raise ConflictError("该任务正在执行，请稍后再试")

        if task["kind"] == "sync":
            if self.sync is None:
                raise ValidationError("同步服务不可用")
            outcome = self.sync.trigger(trigger="manual")
            self._state(task["key"]).update(
                {"running": True, "startedAt": outcome.get("startedAt"), "message": "同步已受理"}
            )
            return {"accepted": True, "key": task["key"]}

        self._state(task["key"]).update(
            {
                "running": True,
                "startedAt": now_iso(),
                "finishedAt": None,
                "message": "选股执行中…",
                "error": None,
            }
        )
        thread = threading.Thread(
            target=self._run_screener, args=(task,), name="vms-task-" + task["key"], daemon=True
        )
        thread.start()
        return {"accepted": True, "key": task["key"]}

    def _run_screener(self, task: dict) -> None:
        key = task["key"]
        kind = task["screenerKind"]
        try:
            outcome = screener.run(self.db, [kind])
            hits = len((outcome.get("results") or {}).get(kind) or [])
            message = f"候选 {outcome.get('candidates')} 只，命中 {hits} 只"
            self._state(key).update(
                {"running": False, "finishedAt": now_iso(), "message": message, "error": None}
            )
            logger.info("任务 %s 完成：%s", key, message)
        except Exception as exc:  # noqa: BLE001 - 后台任务容错，状态写回页面
            self._state(key).update(
                {"running": False, "finishedAt": now_iso(), "message": "", "error": str(exc)}
            )
            logger.warning("任务 %s 失败：%s", key, exc)


def status(db: Database, sync_service=None, runner: TaskRunner | None = None) -> dict:
    """任务清单：排期、运行状态、最近一次运行结果。"""
    sync_state = sync_service.status() if sync_service is not None else {}
    tasks: list[dict] = []
    for task in TASKS:
        item = dict(task)
        if task["kind"] == "sync":
            item["running"] = bool(sync_state.get("running"))
            item["lastRun"] = sync_state.get("lastRun")
            item["nextRunAt"] = _next_run_at(SYNC_HOUR).isoformat(timespec="minutes")
        else:
            item["running"] = bool(runner and runner.is_running(task["key"]))
            item["lastRun"] = db.latest_screener_run(task["screenerKind"])
            item["nextRunAt"] = None
        item["state"] = runner.state(task["key"]) if runner is not None else None
        tasks.append(item)
    return {"tasks": tasks}