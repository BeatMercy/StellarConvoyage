"""美国财政部每日国债收益率曲线（CSV，无需 API Key）。

覆盖 10Y / 30Y / 2Y，是 FRED DGS 系列不可达时的权威替代源。
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime

from ..config import HTTP_TIMEOUT
from ..utils.net import HttpFetchError, fetch_text

TREASURY_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all"
    "?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv"
)

COLUMNS = {
    "2 Yr": "DGS2",
    "10 Yr": "DGS10",
    "30 Yr": "DGS30",
}


def fetch_years(start: date, end: date, *, timeout: float | None = None) -> dict[str, list[tuple[str, float]]]:
    """抓取 start~end 覆盖年份的每日曲线，返回 {列名: [(日期, 收益率)]}。"""
    results: dict[str, list[tuple[str, float]]] = {}
    errors: list[str] = []
    for year in range(start.year, end.year + 1):
        url = TREASURY_URL.format(year=year)
        try:
            text = fetch_text(url, timeout=timeout or HTTP_TIMEOUT)
        except HttpFetchError as exc:
            errors.append(f"{year}: {exc.reason}")
            continue
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            raw_date = (row.get("Date") or "").strip()
            if not raw_date:
                continue
            try:
                day = datetime.strptime(raw_date, "%m/%d/%Y").date()
            except ValueError:
                continue
            if day < start or day > end:
                continue
            iso = day.isoformat()
            for column, value in row.items():
                if not column or column == "Date" or value is None:
                    continue
                cleaned = str(value).strip().replace(",", "")
                if not cleaned:
                    continue
                try:
                    numeric = float(cleaned)
                except ValueError:
                    continue
                results.setdefault(column.strip(), []).append((iso, numeric))
    for column in results:
        results[column].sort(key=lambda item: item[0])
    if not results:
        raise HttpFetchError(TREASURY_URL.format(year=start.year), "财政部数据为空：" + "; ".join(errors[-3:]))
    return results
