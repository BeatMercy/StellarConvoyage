"""美股场外（暗盘）日数据：FINRA Reg SHO Daily Short Sale Volume。

数据口径：
  * FINRA Reg SHO Daily 报表覆盖在 FINRA TRF / ADF 报告的场外成交；
  * ``totalParQuantity`` 是这些场外交易的总股数（包含 ATS 暗池、批发商内部化
    和其他场外成交），不是单一 ATS 暗池成交量；
  * ``shortParQuantity`` 是其中的卖空成交量（Reg SHO 口径，含做市商对冲），
    不等于净空头或做空仓位。

接口不需要 API Key。日频数据通常于美东 18:00 后发布，因此当天盘中一般只能
拿到上一交易日及更早的数据。
"""

from __future__ import annotations

import json

from ..config import HTTP_TIMEOUT
from ..utils.errors import DataSourceError
from ..utils.net import HttpFetchError, fetch_text

FINRA_REGSHO_URL = "https://api.finra.org/data/group/OTCMarket/name/regShoDaily"
SOURCE = "finra_regsho"
FIELDS = (
    "tradeReportDate",
    "securitiesInformationProcessorSymbolIdentifier",
    "shortParQuantity",
    "shortExemptParQuantity",
    "totalParQuantity",
    "marketCode",
    "reportingFacilityCode",
)
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Referer": "https://developer.finra.org/",
}


def _number(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def aggregate_rows(symbol: str, rows: list[dict]) -> list[dict]:
    """把 API 返回的逐场所记录按交易日汇总。"""
    code = str(symbol or "").strip().upper()
    by_date: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_symbol = str(row.get("securitiesInformationProcessorSymbolIdentifier") or "").strip().upper()
        if row_symbol != code:
            continue
        day = str(row.get("tradeReportDate") or "")[:10]
        if not day:
            continue
        entry = by_date.setdefault(
            day,
            {"total_volume": 0.0, "short_volume": 0.0, "short_exempt_volume": 0.0},
        )
        entry["total_volume"] += _number(row.get("totalParQuantity"))
        entry["short_volume"] += _number(row.get("shortParQuantity"))
        entry["short_exempt_volume"] += _number(row.get("shortExemptParQuantity"))

    result: list[dict] = []
    for day in sorted(by_date):
        entry = by_date[day]
        total = entry["total_volume"]
        short = entry["short_volume"]
        result.append(
            {
                "date": day,
                "total_volume": total,
                "short_volume": short,
                "short_exempt_volume": entry["short_exempt_volume"],
                "short_ratio": round(short / total * 100, 4) if total > 0 else None,
            }
        )
    return result


def fetch_daily(symbol: str) -> list[dict]:
    """拉取一只美股当前可用的全部场外日数据（升序）。"""
    code = str(symbol or "").strip().upper()
    if not code:
        return []
    payload = {
        "fields": list(FIELDS),
        "compareFilters": [
            {
                "fieldName": "securitiesInformationProcessorSymbolIdentifier",
                "fieldValue": code,
                "compareType": "EQUAL",
            }
        ],
        "limit": 5000,
    }
    try:
        text = fetch_text(
            FINRA_REGSHO_URL,
            timeout=HTTP_TIMEOUT,
            headers=HEADERS,
            body=json.dumps(payload),
        )
    except HttpFetchError as exc:
        raise DataSourceError(f"FINRA 场外数据不可达：{exc.reason}") from exc
    try:
        data = json.loads(text) if text.strip() else []
    except json.JSONDecodeError as exc:
        raise DataSourceError("FINRA 场外数据返回了无法解析的响应") from exc
    if not isinstance(data, list):
        raise DataSourceError("FINRA 场外数据格式异常")
    return aggregate_rows(code, data)
