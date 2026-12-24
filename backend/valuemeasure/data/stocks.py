"""A 股公司财务数据适配器。

数据源：
  * 实时价格 / 市值 / PE：腾讯行情（qt.gtimg.cn）
  * 主要财务指标：东方财富 datacenter（RPT_F10_FINANCE_MAINFINADATA）
  * 现金流量表：东方财富 datacenter（RPT_F10_FINANCE_GCASHFLOW）

接口不可达或代码不在覆盖范围时，回退到内置演示数据（仅用于离线演示），
并在返回结果中以 source / warning 字段明确标记。
"""

from __future__ import annotations

import json
import math
import threading
import time
from urllib.parse import quote

from ..config import HTTP_TIMEOUT
from ..utils.errors import DataSourceError, ValidationError
from ..utils.net import HttpFetchError, fetch_bytes, fetch_text

TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q={symbol}"
MAIN_URL = (
    "https://datacenter.eastmoney.com/securities/api/data/v1/get"
    "?reportName=RPT_F10_FINANCE_MAINFINADATA&columns=ALL&filter={filter}"
    "&pageNumber=1&pageSize=60&sortTypes=-1&sortColumns=REPORT_DATE&source=HSF10&client=PC"
)
CASHFLOW_URL = (
    "https://datacenter.eastmoney.com/securities/api/data/v1/get"
    "?reportName=RPT_F10_FINANCE_GCASHFLOW&columns=ALL&filter={filter}"
    "&pageNumber=1&pageSize=30&sortTypes=-1&sortColumns=REPORT_DATE&source=HSF10&client=PC"
)
SEARCH_URL = (
    "https://searchapi.eastmoney.com/api/suggest/get"
    "?input={query}&type=14&token=D43BF722C8E33BDC906FB84D85E326E8"
)

EASTMONEY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
    "Connection": "keep-alive",
}

TENCENT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://gu.qq.com/",
}

SOURCE_LABEL = "腾讯行情 · 东方财富财务"
DEMO_LABEL = "内置演示数据"

_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL = 600  # 秒


# --------------------------------------------------------------------------- #
# 代码解析与工具
# --------------------------------------------------------------------------- #
def normalize_code(raw: str) -> dict:
    """把 600519 / sh600519 / 600519.SH 统一成交易所与行情标识。"""
    text = str(raw or "").strip().upper()
    if not text:
        raise ValidationError("请输入 A 股股票代码或名称")
    text = text.replace("SH", "").replace("SZ", "").replace("BJ", "").replace(".", "")
    if not (text.isdigit() and len(text) == 6):
        raise ValidationError("股票代码需为 6 位数字，例如 600519", details={"input": raw})
    code = text
    if code.startswith(("600", "601", "603", "605", "688", "689")):
        exchange, prefix, market = "SH", "1", "沪市A股"
    elif code.startswith(("000", "001", "002", "003", "300", "301")):
        exchange, prefix, market = "SZ", "0", "深市A股"
    elif code.startswith(("8", "4", "920")):
        exchange, prefix, market = "BJ", "0", "北交所"
    else:
        raise ValidationError(f"无法识别的 A 股代码：{code}", details={"input": raw})
    return {
        "code": code,
        "exchange": exchange,
        "secucode": f"{code}.{exchange}",
        "secid": f"{prefix}.{code}",
        "market": market,
    }


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _yi(value: float | None) -> float | None:
    return None if value is None else round(value / 1e8, 2)


def _json_get(url: str, *, timeout: float | None = None) -> dict:
    try:
        text = fetch_text(url, timeout=timeout or HTTP_TIMEOUT, headers=EASTMONEY_HEADERS)
    except HttpFetchError as exc:
        raise DataSourceError(f"A股数据源不可达：{exc.reason}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataSourceError("A股数据源返回了无法解析的响应") from exc
    if not isinstance(payload, dict):
        raise DataSourceError("A股数据源返回格式异常")
    return payload


def _cagr(history: list[dict], key: str, max_years: int = 3) -> float | None:
    """用最近 2~4 个年度数据计算复合增长率。"""
    points = [
        (int(item["year"]), float(item[key]))
        for item in sorted(history, key=lambda row: row["year"])
        if _num(item.get(key)) is not None and float(item[key]) > 0
    ]
    if len(points) < 2:
        return None
    latest = points[-1]
    earliest = points[0]
    for candidate in points:
        if latest[0] - candidate[0] <= max_years:
            earliest = candidate
            break
    years = latest[0] - earliest[0]
    if years <= 0 or earliest[1] <= 0 or latest[1] <= 0:
        return None
    return round((latest[1] / earliest[1]) ** (1.0 / years) - 1.0, 4)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


# --------------------------------------------------------------------------- #
# 构建统一的公司数据
# --------------------------------------------------------------------------- #
def _build_company(
    *,
    code: str,
    name: str,
    exchange: str,
    market: str,
    price: float | None,
    market_cap: float | None,
    pe: float | None,
    pb: float | None,
    shares: float | None,
    annual_rows: list[dict],
    cashflow_by_date: dict[str, dict] | None,
    source: str,
    source_label: str,
    latest_report: str | None = None,
    warning: str | None = None,
) -> dict:
    if not annual_rows:
        raise DataSourceError("未找到该公司的年度财务数据")

    history: list[dict] = []
    for row in sorted(annual_rows, key=lambda item: item["date"], reverse=True)[:5]:
        date = row["date"]
        cash = (cashflow_by_date or {}).get(date) or {}
        ocf = _num(row.get("operatingCashFlow"))
        capex = _num(cash.get("capex"))
        fcf = ocf - capex if ocf is not None and capex is not None else None
        history.append(
            {
                "year": int(date[:4]),
                "reportDate": date,
                "revenue": _yi(_num(row.get("revenue"))),
                "netProfit": _yi(_num(row.get("netProfit"))),
                "operatingCashFlow": _yi(ocf),
                "capex": _yi(capex),
                "freeCashFlow": _yi(fcf),
            }
        )
    history.sort(key=lambda item: item["year"])

    latest = history[-1]
    latest_row = next((row for row in annual_rows if row["date"] == latest["reportDate"]), {})
    revenue = latest["revenue"]
    net_profit = latest["netProfit"]
    ocf = latest["operatingCashFlow"]
    fcf = latest["freeCashFlow"]
    if market_cap is None and price is not None and shares is not None:
        market_cap = price * shares

    metrics = []
    for key, label, value, note in (
        ("netProfit", "归母净利润", net_profit, "DCF 的常用现金流代理，稳定且可跨行业比较"),
        ("operatingCashFlow", "经营现金流", ocf, "经营现金净流量，能反映利润的现金含量"),
        ("freeCashFlow", "自由现金流", fcf, "经营现金流 − 资本开支，最接近股东可分配现金"),
    ):
        cagr = _cagr(history, key)
        available = value is not None and value > 0
        metrics.append(
            {
                "key": key,
                "label": label,
                "value": value,
                "unit": "亿元",
                "cagr": cagr,
                "cagrDisplay": f"{cagr * 100:+.1f}%" if cagr is not None else "—",
                "available": available,
                "note": note,
            }
        )

    default_metric = next((item for item in metrics if item["available"]), None)
    suggested = {
        "cashFlow": default_metric["value"] if default_metric else None,
        "nearTermGrowth": _clamp((default_metric["cagr"] if default_metric and default_metric["cagr"] is not None else 0.05), -0.10, 0.30),
        "highGrowthYears": 5,
        "terminalGrowth": 0.03,
        "riskPremium": 0.035,
        "horizon": 10,
        "pathShape": "linear",
    }

    return {
        "code": code,
        "name": name,
        "exchange": exchange,
        "market": market,
        "price": round(price, 2) if price is not None else None,
        "marketCap": round(market_cap, 2) if market_cap is not None else None,
        "pe": round(pe, 2) if pe is not None else None,
        "pb": round(pb, 2) if pb is not None else None,
        "shares": round(shares, 2) if shares is not None else None,
        "currency": "CNY",
        "source": source,
        "sourceLabel": source_label,
        "warning": warning,
        "dataAsOf": f"{latest['reportDate']} 年报",
        "latestReport": latest_report,
        "latestAnnual": {
            "reportDate": latest["reportDate"],
            "revenue": revenue,
            "netProfit": net_profit,
            "operatingCashFlow": ocf,
            "freeCashFlow": fcf,
            "eps": _num(latest_row.get("eps")),
            "roe": _num(latest_row.get("roe")),
            "grossMargin": _num(latest_row.get("grossMargin")),
            "netMargin": round(net_profit / revenue * 100, 2) if revenue and net_profit is not None and revenue > 0 else None,
            "revenueGrowth": _num(latest_row.get("revenueGrowth")),
            "profitGrowth": _num(latest_row.get("profitGrowth")),
        },
        "history": history,
        "metrics": metrics,
        "defaultMetric": default_metric["key"] if default_metric else None,
        "suggested": suggested,
        "disclaimer": "财务数据来自公开披露；DCF 结果为模型模拟，不构成投资建议。",
    }


# --------------------------------------------------------------------------- #
# 行情与财务抓取
# --------------------------------------------------------------------------- #
def _fetch_quote(code_info: dict) -> dict:
    """腾讯行情：价格、总市值、PE、PB、涨跌幅（GBK 文本）。"""
    symbol = f"{code_info['exchange'].lower()}{code_info['code']}"
    url = TENCENT_QUOTE_URL.format(symbol=symbol)
    try:
        raw = fetch_bytes(url, timeout=12, headers=TENCENT_HEADERS).decode("gbk", errors="replace")
    except HttpFetchError as exc:
        raise DataSourceError(f"行情数据源不可达：{exc.reason}") from exc
    if '="' not in raw:
        raise DataSourceError("未找到该股票的行情数据")
    body = raw.split('="', 1)[1].rsplit('";', 1)[0]
    parts = body.split("~")
    if len(parts) < 47 or not parts[3]:
        raise DataSourceError("行情数据格式异常")

    def field(index: int) -> float | None:
        return _num(parts[index]) if index < len(parts) else None

    market_cap = field(45) or field(44)
    quote_time = None
    raw_time = parts[30] if len(parts) > 30 else ""
    if len(raw_time) >= 14 and raw_time.isdigit():
        quote_time = (
            f"{raw_time[0:4]}-{raw_time[4:6]}-{raw_time[6:8]} "
            f"{raw_time[8:10]}:{raw_time[10:12]}:{raw_time[12:14]}"
        )
    return {
        "name": "".join(parts[1].split()),
        "price": field(3),
        "marketCap": market_cap,
        "pe": field(39),
        "pb": field(46),
        "changePct": field(32),
        "quoteTime": quote_time,
    }


def _fetch_annual_rows(secucode: str) -> tuple[list[dict], str | None]:
    filter_expr = quote(f'(SECUCODE="{secucode}")', safe="")
    payload = _json_get(MAIN_URL.format(filter=filter_expr))
    result = payload.get("result") or {}
    rows = result.get("data") or []
    if not rows:
        raise DataSourceError("未找到该公司的财务数据")
    latest_report = None
    for row in rows:
        date = str(row.get("REPORT_DATE") or "")[:10]
        if date:
            latest_report = date
            break
    annual = []
    for row in rows:
        date = str(row.get("REPORT_DATE") or "")[:10]
        if not date.endswith("12-31"):
            continue
        annual.append(
            {
                "date": date,
                "revenue": _num(row.get("TOTALOPERATEREVE")),
                "netProfit": _num(row.get("PARENTNETPROFIT")),
                "operatingCashFlow": _num(row.get("NETCASH_OPERATE_PK"))
                or (
                    _num(row.get("MGJYXJJE")) * _num(row.get("TOTAL_SHARE"))
                    if _num(row.get("MGJYXJJE")) is not None and _num(row.get("TOTAL_SHARE")) is not None
                    else None
                ),
                "eps": _num(row.get("EPSJB")),
                "roe": _num(row.get("ROEJQ")),
                "grossMargin": _num(row.get("XSMLL")),
                "revenueGrowth": _num(row.get("TOTALOPERATEREVETZ")),
                "profitGrowth": _num(row.get("PARENTNETPROFITTZ")),
                "shares": _num(row.get("TOTAL_SHARE")),
            }
        )
    if not annual:
        raise DataSourceError("该公司暂无年度财务数据")
    annual.sort(key=lambda item: item["date"], reverse=True)
    return annual, latest_report


def _fetch_cashflow(secucode: str) -> dict[str, dict]:
    filter_expr = quote(f'(SECUCODE="{secucode}")', safe="")
    try:
        payload = _json_get(CASHFLOW_URL.format(filter=filter_expr))
    except DataSourceError:
        return {}
    rows = (payload.get("result") or {}).get("data") or []
    result: dict[str, dict] = {}
    for row in rows:
        date = str(row.get("REPORT_DATE") or "")[:10]
        if not date.endswith("12-31"):
            continue
        capex = _num(row.get("CONSTRUCT_LONG_ASSET"))
        if date not in result:
            result[date] = {"capex": abs(capex) if capex is not None else None}
    return result


def _fetch_eastmoney(code_info: dict) -> dict:
    quote = _fetch_quote(code_info)
    annual, latest_report = _fetch_annual_rows(code_info["secucode"])
    cashflow = _fetch_cashflow(code_info["secucode"])
    latest_row = annual[0]
    shares = _num(latest_row.get("shares"))
    if not shares and quote.get("marketCap") and quote.get("price"):
        shares = quote["marketCap"] * 1e8 / quote["price"]
    shares = shares / 1e8 if shares else None
    company = _build_company(
        code=code_info["code"],
        name=quote.get("name") or code_info["code"],
        exchange=code_info["exchange"],
        market=code_info["market"],
        price=quote.get("price"),
        market_cap=quote.get("marketCap"),
        pe=quote.get("pe"),
        pb=quote.get("pb"),
        shares=shares,
        annual_rows=[
            {**row, "date": row["date"]}
            for row in annual
        ],
        cashflow_by_date=cashflow,
        source="eastmoney",
        source_label=SOURCE_LABEL,
        latest_report=latest_report,
    )
    company["quoteTime"] = quote.get("quoteTime")
    return company


# --------------------------------------------------------------------------- #
# 内置演示数据（离线兜底）
# --------------------------------------------------------------------------- #
_DEMO_RAW: dict[str, dict] = {
    "600519": {
        "name": "贵州茅台",
        "exchange": "SH",
        "market": "沪市A股",
        "price": 1453.00,
        "marketCap": 18163.69,
        "pe": 21.13,
        "pb": 6.70,
        "shares": 12.5008,
        "history": [
            {"year": 2023, "revenue": 1505.60, "netProfit": 747.34, "operatingCashFlow": 665.93, "capex": 26.20},
            {"year": 2024, "revenue": 1741.44, "netProfit": 862.28, "operatingCashFlow": 924.64, "capex": 46.79},
            {"year": 2025, "revenue": 1720.54, "netProfit": 823.20, "operatingCashFlow": 615.22, "capex": 31.28},
        ],
    },
    "000858": {
        "name": "五粮液",
        "exchange": "SZ",
        "market": "深市A股",
        "price": 118.50,
        "marketCap": 4600.00,
        "pe": 14.80,
        "pb": 3.10,
        "shares": 38.82,
        "history": [
            {"year": 2023, "revenue": 832.72, "netProfit": 302.11, "operatingCashFlow": 320.50, "capex": 25.60},
            {"year": 2024, "revenue": 891.75, "netProfit": 318.53, "operatingCashFlow": 345.20, "capex": 28.10},
            {"year": 2025, "revenue": 920.40, "netProfit": 325.80, "operatingCashFlow": 352.60, "capex": 29.40},
        ],
    },
    "300750": {
        "name": "宁德时代",
        "exchange": "SZ",
        "market": "深市A股",
        "price": 260.00,
        "marketCap": 11500.00,
        "pe": 18.50,
        "pb": 5.20,
        "shares": 44.23,
        "history": [
            {"year": 2023, "revenue": 4009.17, "netProfit": 441.21, "operatingCashFlow": 928.10, "capex": 336.20},
            {"year": 2024, "revenue": 3620.13, "netProfit": 507.45, "operatingCashFlow": 970.20, "capex": 310.50},
            {"year": 2025, "revenue": 3900.00, "netProfit": 620.00, "operatingCashFlow": 1050.00, "capex": 300.00},
        ],
    },
    "002594": {
        "name": "比亚迪",
        "exchange": "SZ",
        "market": "深市A股",
        "price": 105.00,
        "marketCap": 9500.00,
        "pe": 21.00,
        "pb": 5.80,
        "shares": 90.48,
        "history": [
            {"year": 2023, "revenue": 6023.15, "netProfit": 300.41, "operatingCashFlow": 1697.20, "capex": 1220.50},
            {"year": 2024, "revenue": 7771.02, "netProfit": 402.54, "operatingCashFlow": 1334.90, "capex": 1000.20},
            {"year": 2025, "revenue": 8200.00, "netProfit": 450.00, "operatingCashFlow": 1200.00, "capex": 800.00},
        ],
    },
    "600036": {
        "name": "招商银行",
        "exchange": "SH",
        "market": "沪市A股",
        "price": 45.00,
        "marketCap": 11350.00,
        "pe": 7.50,
        "pb": 1.20,
        "shares": 252.20,
        "history": [
            {"year": 2023, "revenue": 3391.23, "netProfit": 1466.02, "operatingCashFlow": None, "capex": None},
            {"year": 2024, "revenue": 3374.88, "netProfit": 1483.91, "operatingCashFlow": None, "capex": None},
            {"year": 2025, "revenue": 3400.00, "netProfit": 1500.00, "operatingCashFlow": None, "capex": None},
        ],
    },
    "000333": {
        "name": "美的集团",
        "exchange": "SZ",
        "market": "深市A股",
        "price": 78.00,
        "marketCap": 5900.00,
        "pe": 14.50,
        "pb": 3.20,
        "shares": 75.64,
        "history": [
            {"year": 2023, "revenue": 3737.10, "netProfit": 337.20, "operatingCashFlow": 579.00, "capex": 120.00},
            {"year": 2024, "revenue": 4090.84, "netProfit": 385.37, "operatingCashFlow": 605.00, "capex": 130.00},
            {"year": 2025, "revenue": 4300.00, "netProfit": 410.00, "operatingCashFlow": 640.00, "capex": 140.00},
        ],
    },
}


def demo_company(code: str) -> dict | None:
    raw = _DEMO_RAW.get(code)
    if not raw:
        return None
    rows = [
        {
            "date": f"{item['year']}-12-31",
            "revenue": item["revenue"] * 1e8,
            "netProfit": item["netProfit"] * 1e8,
            "operatingCashFlow": (item["operatingCashFlow"] * 1e8) if item["operatingCashFlow"] is not None else None,
            "eps": None,
            "roe": None,
            "grossMargin": None,
            "revenueGrowth": None,
            "profitGrowth": None,
            "shares": raw["shares"] * 1e8,
        }
        for item in raw["history"]
    ]
    cashflow = {
        f"{item['year']}-12-31": {"capex": (item["capex"] * 1e8) if item["capex"] is not None else None}
        for item in raw["history"]
    }
    return _build_company(
        code=code,
        name=raw["name"],
        exchange=raw["exchange"],
        market=raw["market"],
        price=raw["price"],
        market_cap=raw["marketCap"],
        pe=raw["pe"],
        pb=raw["pb"],
        shares=raw["shares"],
        annual_rows=rows,
        cashflow_by_date=cashflow,
        source="demo",
        source_label=DEMO_LABEL,
        warning="外部财务数据源不可达，当前展示内置演示数据，请谨慎参考。",
    )


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #
def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def fetch_company(raw_code: str) -> dict:
    code_info = normalize_code(raw_code)
    key = code_info["code"]
    now = time.time()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and now - cached[0] < _CACHE_TTL:
            return cached[1]

    try:
        company = _fetch_eastmoney(code_info)
    except (DataSourceError, HttpFetchError, OSError) as exc:
        fallback = demo_company(key)
        if fallback is None:
            raise DataSourceError(
                f"无法获取 {key} 的财务数据：{exc}",
                details={"code": key},
            ) from exc
        company = fallback
        company["warning"] = f"外部数据源不可达（{exc}），已回退到内置演示数据。"

    with _CACHE_LOCK:
        _CACHE[key] = (now, company)
    return company


def search_stocks(query: str) -> list[dict]:
    text = str(query or "").strip()
    if not text:
        return []
    try:
        payload = _json_get(SEARCH_URL.format(query=quote(text)), timeout=10)
    except DataSourceError:
        return []
    items = ((payload.get("QuotationCodeTable") or {}).get("Data")) or []
    results: list[dict] = []
    for item in items:
        classify = str(item.get("Classify") or "")
        security_type = str(item.get("SecurityTypeName") or "")
        if classify != "AStock" and "A" not in security_type:
            continue
        code = str(item.get("Code") or "").strip()
        if not (code.isdigit() and len(code) == 6):
            continue
        try:
            info = normalize_code(code)
        except ValidationError:
            continue
        results.append(
            {
                "code": code,
                "name": str(item.get("Name") or "").strip(),
                "exchange": info["exchange"],
                "market": info["market"],
                "quoteId": item.get("QuoteID"),
            }
        )
        if len(results) >= 8:
            break
    return results
