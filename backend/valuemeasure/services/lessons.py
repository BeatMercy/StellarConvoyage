"""交易前必看 · 经验总结：读取 docs/TradeConclude 下的案例清单并装配前端载荷。

案例清单（docs/TradeConclude/index.json）是唯一数据源：同目录下的通达信截图
通过 /docs/<相对路径> 直接对外提供，前端只消费本模块装配好的 JSON。
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from .. import config
from ..utils.errors import NotFoundError

MANIFEST_NAME = "index.json"

_EMPTY_MANIFEST: dict = {
    "title": "交易前必看 · 经验总结",
    "subtitle": "",
    "intro": "",
    "updatedAt": None,
    "tips": [],
    "principles": [],
    "cases": [],
}


def manifest_path() -> Path:
    """案例清单文件的绝对路径。"""
    return config.TRADE_CONCLUDE_DIR / MANIFEST_NAME


def load_manifest() -> dict:
    """读取并校验案例清单；文件缺失或损坏时返回空结构，不影响服务启动。"""
    path = manifest_path()
    if not path.exists():
        return dict(_EMPTY_MANIFEST)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return dict(_EMPTY_MANIFEST)
    if not isinstance(payload, dict):
        return dict(_EMPTY_MANIFEST)
    merged = dict(_EMPTY_MANIFEST)
    merged.update(payload)
    merged["tips"] = [str(item) for item in (payload.get("tips") or []) if str(item).strip()]
    merged["principles"] = payload.get("principles") or []
    merged["cases"] = payload.get("cases") or []
    return merged


def _conclude_prefix() -> str:
    """TradeConclude 目录相对 docs 根目录的路径片段。"""
    try:
        relative = config.TRADE_CONCLUDE_DIR.resolve().relative_to(
            config.DOCS_DIR.resolve()
        )
    except (ValueError, OSError):
        return "TradeConclude"
    return relative.as_posix()


def _docs_relative(case_dir: str, file_name: str) -> str:
    parts = [p for p in (str(case_dir or ""), str(file_name or "")) if p]
    cleaned = [p.replace("\\", "/").strip("/") for p in parts]
    return "/".join([_conclude_prefix(), *cleaned])


def _asset(relative: str) -> dict:
    """把仓库内相对路径转成可访问的 URL，并标记文件是否真实存在。"""
    rel = str(relative or "").replace("\\", "/").lstrip("/")
    return {
        "url": "/docs/" + quote(rel, safe="/"),
        "path": rel,
        "available": (config.DOCS_DIR / rel).is_file(),
    }


def _chart(case_dir: str, raw: dict) -> dict:
    chart = dict(raw or {})
    asset = _asset(_docs_relative(case_dir, chart.get("file")))
    chart["url"] = asset["url"]
    chart["path"] = asset["path"]
    chart["available"] = asset["available"]
    chart.setdefault("caption", chart.get("file", ""))
    return chart


def _outcome(raw: dict) -> dict:
    outcome = dict(raw or {})
    change = outcome.get("changePct")
    if isinstance(change, (int, float)):
        outcome["changePct"] = round(float(change), 2)
    return outcome


def _signal(case_dir: str, raw: dict, with_charts: bool) -> dict:
    signal = dict(raw or {})
    indicator = dict(signal.get("indicator") or {})
    signal["indicator"] = indicator
    signal["outcome"] = _outcome(signal.get("outcome"))
    if with_charts:
        signal["charts"] = [
            _chart(case_dir, item) for item in (signal.get("charts") or [])
        ]
    else:
        signal.pop("charts", None)
    return signal


def _case_summary(case: dict) -> dict:
    stock = dict(case.get("stock") or {})
    signals = case.get("signals") or []
    return {
        "id": case.get("id"),
        "title": case.get("title"),
        "subtitle": case.get("subtitle"),
        "stock": stock,
        "context": case.get("context"),
        "signalCount": len(signals),
        "signals": [_signal(case.get("dir", ""), item, False) for item in signals],
    }


def _case_detail(case: dict) -> dict:
    detail = _case_summary(case)
    detail["dir"] = case.get("dir", "")
    detail["principleId"] = case.get("principleId")
    detail["conclusion"] = dict(case.get("conclusion") or {})
    detail["boundary"] = case.get("boundary")
    summary_chart = case.get("summaryChart")
    detail["summaryChart"] = _chart(case.get("dir", ""), summary_chart) if summary_chart else None
    detail["signals"] = [
        _signal(case.get("dir", ""), item, True) for item in (case.get("signals") or [])
    ]
    return detail


def list_payload() -> dict:
    """页面主载荷：悬浮轮播用的短句 + 原则 + 案例清单。"""
    manifest = load_manifest()
    cases = [case for case in manifest.get("cases") or [] if isinstance(case, dict)]
    return {
        "title": manifest.get("title"),
        "subtitle": manifest.get("subtitle"),
        "intro": manifest.get("intro"),
        "updatedAt": manifest.get("updatedAt"),
        "manifestPath": _asset(_docs_relative("", MANIFEST_NAME))["path"],
        "tips": [item for item in manifest.get("tips") or [] if isinstance(item, str)],
        "principles": [item for item in manifest.get("principles") or [] if isinstance(item, dict)],
        "cases": [_case_summary(case) for case in cases],
        "count": len(cases),
    }


def case_payload(case_id: str) -> dict:
    """单个案例的完整载荷（含截图链接）。"""
    key = str(case_id or "").strip()
    if not key:
        raise NotFoundError("缺少案例 id")
    manifest = load_manifest()
    for case in manifest.get("cases") or []:
        if not isinstance(case, dict):
            continue
        if str(case.get("id")) == key:
            return _case_detail(case)
    raise NotFoundError(f"未找到案例 {key}")
