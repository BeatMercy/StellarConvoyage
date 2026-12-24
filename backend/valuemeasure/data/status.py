"""数据状态汇总：数据模式、序列覆盖度、来源标签。"""

from __future__ import annotations

from ..config import CORE_SERIES, SERIES, SERIES_BY_ID, SOURCE_LABELS
from ..db import Database

REAL_SOURCES = {"fred", "treasury", "nyfed"}


def data_mode(database: Database) -> str:
    real = 0
    tracked = 0
    for series_id in CORE_SERIES + ("HYOAS",):
        latest = database.latest(series_id)
        if not latest:
            continue
        tracked += 1
        if latest["source"] in REAL_SOURCES:
            real += 1
    if real == 0:
        return "demo"
    if real >= tracked:
        return "live"
    return "mixed"


def series_status(database: Database) -> list[dict]:
    coverage = database.coverage()
    statuses: list[dict] = []
    for definition in SERIES:
        latest = database.latest(definition.id)
        cover = coverage.get(definition.id, {})
        source = latest["source"] if latest else "none"
        statuses.append(
            {
                "id": definition.id,
                "name": definition.name,
                "shortName": definition.short_name,
                "unit": definition.unit,
                "category": definition.category,
                "description": definition.description,
                "value": latest["value"] if latest else None,
                "date": latest["date"] if latest else None,
                "source": source,
                "sourceLabel": SOURCE_LABELS.get(source, source),
                "isReal": source in REAL_SOURCES,
                "count": cover.get("count", 0),
                "first": cover.get("first"),
                "last": cover.get("last"),
                "sources": cover.get("sources", {}),
                "demoOnly": definition.demo_only,
            }
        )
    return statuses


def coverage_summary(database: Database) -> dict:
    coverage = database.coverage()
    all_dates = [item["last"] for item in coverage.values() if item.get("last")]
    first_dates = [item["first"] for item in coverage.values() if item.get("first")]
    return {
        "totalObservations": database.count(),
        "seriesCount": len(coverage),
        "firstDate": min(first_dates) if first_dates else None,
        "lastDate": max(all_dates) if all_dates else None,
        "coverage": coverage,
    }
