"""选股数据源：全 A 快照、候选股日线、财务指标、指数成分股。

前三个来源都走东方财富公开接口：

  * 全 A 快照（clist）：一次分页拿全市场行情 + ROE / 60 日涨幅 / 估值 / 成交额；
  * 候选日线（push2his，腾讯兜底）：逐只抓前复权日线，用于通达信口径的趋势判定；
  * 财务指标（F10 主要财务指标）：ROE / ROIC / 每股经营现金流 / 经营现金流净额。

请求全部并发：全 A 快照约 56 页，候选 100 只日线 + 100 次财务查询，
一轮选股的网络耗时控制在 1 分钟以内。
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Iterable

from .. import config
from ..utils.errors import DataSourceError

logger = logging.getLogger("valuemeasure.screener_data")

CLIST_URL = (
    "https://push2.eastmoney.com/api/qt/clist/get?"
    "pn={page}&pz={size}&po=1&np=1&fltt=2&invt=2&fid=f20"
    "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
    "&fields=f2,f3,f6,f8,f9,f12,f13,f14,f15,f16,f17,f18,f20,f21,f23,f24,f25,f37,f40,f45,f46"
)

KLINE_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
    "secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
    "&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
    "&klt=101&fqt=1&end=20500101&lmt={limit}"
)

TENCENT_KLINE_URL = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{limit},qfq"
)

SINA_KLINE_URL = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "CN_MarketData.getKLineData?symbol={symbol}&scale=240&ma=no&datalen={limit}"
)

INDEX_URL = (
    "https://push2his.eastmoney.com/api/qt/stock/kline/get?"
    "secid=1.000001&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f53"
    "&klt=101&fqt=0&end=20991231&lmt=10"
)

F10_URL = (
    "https://datacenter-web.eastmoney.com/api/data/v1/get?"
    "reportName=RPT_F10_FINANCE_MAINFINADATA&columns=ALL"
    "&filter=(SECUCODE%3D%22{code}%22)&pageSize={size}"
    "&sortColumns=REPORT_DATE&sortTypes=-1&source=WEB&client=WEB"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
}

CSINDEX_CONS_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/"
    "{index}cons.xls"
)
SINA_INDEX_CONS_URL = (
    "https://vip.stock.finance.sina.com.cn/corp/go.php/vII_NewestComponent/indexid/{index}.phtml"
)
SINA_INDEX_CONS_PAGE_URL = (
    "https://vip.stock.finance.sina.com.cn/corp/view/vII_NewestComponent.php"
    "?page={page}&indexid={index}"
)
# 新浪「最新成份」表格行：品种代码 / 品种名称 / 纳入日期
_INDEX_ROW = re.compile(
    r"<td>\s*<div align=\"center\">(\d{6})</div></td>\s*"
    r"<td>\s*<div align=\"center\">\s*<a[^>]*>(.*?)</a>\s*</div></td>\s*"
    r"<td>\s*<div align=\"center\">([0-9\-]{8,10})</div>",
    re.S,
)
_INDEX_PAGES = re.compile(r"共\s*(\d+)\s*页")
_INDEX_CACHE: dict[str, tuple[float, list[dict]]] = {}

PAGE_SIZE = 100
FETCH_TIMEOUT = 12.0


def _fetch_text(url: str, timeout: float = FETCH_TIMEOUT, attempts: int = 2) -> str:
    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001 - 网络抖动重试
            last_error = exc
            if attempt < attempts - 1:
                logger.warning("请求失败，重试 %d/%d：%s", attempt + 1, attempts, exc)
    raise DataSourceError(f"行情源不可达：{last_error}")


def _fetch_json(url: str, timeout: float = FETCH_TIMEOUT, attempts: int = 2) -> dict:
    text = _fetch_text(url, timeout=timeout, attempts=attempts)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataSourceError("行情源返回了无法解析的响应") from exc


def _number(value, default: float = 0.0) -> float:
    try:
        if value is None or value == "" or value == "-":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _optional_number(value) -> float | None:
    try:
        if value is None or value == "" or value == "-":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def to_number(value, default: float = 0.0) -> float:
    """宽松数值解析：空值 / 非数字一律回落到默认值。"""
    return _number(value, default)


def to_optional_number(value) -> float | None:
    """宽松数值解析：空值 / 非数字返回 None（表示「没有这个指标」）。"""
    return _optional_number(value)


# --------------------------------------------------------------------------- #
# 代码归类
# --------------------------------------------------------------------------- #
def board_of(code: str) -> str:
    """按代码前缀判定板块：沪深主板 + 双创，北交所单列。"""
    text = str(code or "").strip()
    if len(text) != 6 or not text.isdigit():
        return "其他"
    if text.startswith(("600", "601", "603", "605")):
        return "沪主板"
    if text.startswith(("000", "001", "002", "003")):
        return "深主板"
    if text.startswith(("300", "301")):
        return "创业板"
    if text.startswith(("688", "689")):
        return "科创板"
    if text.startswith(("4", "8", "920")):
        return "北交所"
    return "其他"


def market_of(code: str) -> str:
    return "SH" if str(code).startswith("6") else "SZ"


def secid_of(code: str) -> str:
    return f"{'1' if str(code).startswith('6') else '0'}.{code}"


def is_wide_board(code: str) -> bool:
    """双创板按 20cm 口径处理（阴幅分档放宽）。"""
    return board_of(code) in {"创业板", "科创板"}


# --------------------------------------------------------------------------- #
# 全 A 快照
# --------------------------------------------------------------------------- #
def latest_trade_date(timeout: float = FETCH_TIMEOUT) -> str:
    payload = _fetch_json(INDEX_URL, timeout=timeout)
    lines = ((payload.get("data") or {}).get("klines")) or []
    if not lines:
        from datetime import date

        return date.today().isoformat()
    return str(lines[-1].split(",")[0])[:10]


def _fetch_page(page: int, timeout: float) -> list[dict]:
    try:
        payload = _fetch_json(
            CLIST_URL.format(page=page, size=PAGE_SIZE), timeout=timeout, attempts=1
        )
    except Exception as exc:  # noqa: BLE001 - 单页失败不影响整体
        logger.warning("全 A 快照第 %d 页失败：%s", page, exc)
        return []
    return list(((payload.get("data") or {}).get("diff")) or [])


def fetch_universe_snapshot(timeout: float = FETCH_TIMEOUT) -> tuple[str, list[dict]]:
    """抓全 A 实时快照。返回 (trade_date, rows)。"""
    first = _fetch_json(CLIST_URL.format(page=1, size=PAGE_SIZE), timeout=timeout)
    data = first.get("data") or {}
    total = int(data.get("total") or 0)
    rows = list(data.get("diff") or [])
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    if pages > 1:
        with ThreadPoolExecutor(max_workers=min(8, pages)) as pool:
            for batch in pool.map(lambda page: _fetch_page(page, timeout), range(2, pages + 1)):
                rows.extend(batch)
    trade_date = latest_trade_date(timeout=timeout)
    return trade_date, rows


def market_return_pct(rows: Iterable[dict]) -> float:
    """按流通市值加权的全市场涨跌幅（%），代表「整体市场」方向。

    兼容三种行风格：东财 clist 原始行（f21 / f3）、内存归一化行
    （floatCap / changePct）、本地快照行（float_cap / change_pct）。
    """
    total = 0.0
    move = 0.0
    for row in rows:
        cap = _number(row.get("floatCap", row.get("float_cap", row.get("f21"))))
        if cap <= 0:
            continue
        change = _number(row.get("changePct", row.get("change_pct", row.get("f3"))))
        total += cap
        move += cap * change
    return move / total if total else 0.0


def select_candidates(
    rows: Iterable[dict],
    limit: int | None = None,
    min_amount: float | None = None,
    boards: tuple[str, ...] | None = None,
) -> list[dict]:
    """从全 A 快照里挑候选池：板块过滤 + 流动性过滤 + 按成交额降序。"""
    limit = int(limit if limit is not None else config.SCREENER_CANDIDATE_LIMIT)
    min_amount = float(
        min_amount if min_amount is not None else config.SCREENER_MIN_AMOUNT
    )
    allowed = tuple(boards or config.SCREENER_BOARDS)
    picked: list[dict] = []
    for row in rows:
        code = str(row.get("f12") or "").strip()
        name = str(row.get("f14") or "").strip()
        if len(code) != 6 or not code.isdigit():
            continue
        if any(tag in name for tag in ("ST", "退")):
            continue
        board = board_of(code)
        if board not in allowed:
            continue
        close = _number(row.get("f2"))
        amount = _number(row.get("f6"))
        if close <= 0 or amount < min_amount:
            continue
        picked.append(
            {
                "code": code,
                "name": name,
                "market": market_of(code),
                "board": board,
                "close": round(close, 3),
                "changePct": round(_number(row.get("f3")), 2),
                "amount": amount,
                "turnover": round(_number(row.get("f8")), 2),
                "pe": _optional_number(row.get("f9")),
                "pb": _optional_number(row.get("f23")),
                "floatCap": _number(row.get("f21")),
                "totalCap": _number(row.get("f20")),
                "return60": _optional_number(row.get("f24")),
                "returnYtd": _optional_number(row.get("f25")),
                "roe": _optional_number(row.get("f37")),
                "revenue": _number(row.get("f40")),
                "netProfit": _number(row.get("f45")),
            }
        )
    picked.sort(key=lambda item: item["amount"], reverse=True)
    return picked[:limit]


def candidates_from_snapshot(
    rows: Iterable[dict],
    limit: int | None = None,
    min_amount: float | None = None,
    boards: tuple[str, ...] | None = None,
) -> list[dict]:
    """从本地 stock_daily_snapshot 行挑候选池（字段已归一化）。"""
    limit = int(limit if limit is not None else config.SCREENER_CANDIDATE_LIMIT)
    min_amount = float(
        min_amount if min_amount is not None else config.SCREENER_MIN_AMOUNT
    )
    allowed = tuple(boards or config.SCREENER_BOARDS)
    picked: list[dict] = []
    for row in rows:
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if len(code) != 6 or not code.isdigit():
            continue
        if any(tag in name for tag in ("ST", "退")):
            continue
        board = str(row.get("board") or board_of(code))
        if board not in allowed:
            continue
        close = _number(row.get("close"))
        amount = _number(row.get("amount"))
        if close <= 0 or amount < min_amount:
            continue
        picked.append(
            {
                "code": code,
                "name": name,
                "market": market_of(code),
                "board": board,
                "close": round(close, 3),
                "changePct": round(_number(row.get("change_pct")), 2),
                "amount": amount,
                "turnover": round(_number(row.get("turnover")), 2),
                "pe": _optional_number(row.get("pe")),
                "pb": _optional_number(row.get("pb")),
                "floatCap": _number(row.get("float_cap")),
                "totalCap": _number(row.get("total_cap")),
                "return60": _optional_number(row.get("return60")),
                "returnYtd": _optional_number(row.get("return_ytd")),
                "roe": _optional_number(row.get("roe")),
                "revenue": 0.0,
                "netProfit": _number(row.get("net_profit")),
            }
        )
    picked.sort(key=lambda item: item["amount"], reverse=True)
    return picked[:limit]


def snapshot_rows_from_clist(rows: Iterable[dict]) -> list[dict]:
    """东财 clist 原始行 -> 本地快照表用的归一化行。"""
    normalized: list[dict] = []
    for item in rows:
        code = str(item.get("f12") or "").strip()
        if len(code) != 6 or not code.isdigit():
            continue
        normalized.append(
            {
                "code": code,
                "name": str(item.get("f14") or "").strip(),
                "board": board_of(code),
                "close": _number(item.get("f2")),
                "changePct": _number(item.get("f3")),
                "amount": _number(item.get("f6")),
                "turnover": _number(item.get("f8")),
                "pe": _optional_number(item.get("f9")),
                "pb": _optional_number(item.get("f23")),
                "floatCap": _number(item.get("f21")),
                "totalCap": _number(item.get("f20")),
                "return60": _optional_number(item.get("f24")),
                "returnYtd": _optional_number(item.get("f25")),
                "roe": _optional_number(item.get("f37")),
                "revenue": _number(item.get("f40")),
                "netProfit": _number(item.get("f45")),
            }
        )
    return normalized


# --------------------------------------------------------------------------- #
# 指数成分股（新浪最新成份）
# --------------------------------------------------------------------------- #
def _fetch_gbk(url: str, timeout: float = FETCH_TIMEOUT, attempts: int = 2) -> str:
    """新浪的成分页是 GB2312 编码，不能按 UTF-8 解。"""
    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers={**HEADERS, "Referer": "https://finance.sina.com.cn/"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("gb18030", errors="replace")
        except Exception as exc:  # noqa: BLE001 - 网络抖动重试
            last_error = exc
            if attempt < attempts - 1:
                logger.warning("成分页请求失败，重试 %d/%d：%s", attempt + 1, attempts, exc)
    raise DataSourceError(f"指数成分页不可达：{last_error}")


def parse_index_constituents(html: str) -> tuple[list[dict], int]:
    """解析新浪「最新成份」页：返回 (成分行, 总页数)。"""
    rows = [
        {"code": code, "name": re.sub(r"\s+", "", name), "inDate": in_date}
        for code, name, in_date in _INDEX_ROW.findall(html)
    ]
    pages = _INDEX_PAGES.search(html)
    return rows, int(pages.group(1)) if pages else 1


def parse_csindex_cons(data: bytes) -> list[dict]:
    """解析中证指数官网的成分 xls（表头：日期 / 指数代码 / … / 成份券代码 / 成份券名称）。"""
    import xlrd  # 延迟导入：没装 xlrd 时上层会回退到新浪成分页

    book = xlrd.open_workbook(file_contents=data)
    sheet = book.sheet_by_index(0)
    if sheet.nrows < 2:
        return []
    header = [str(sheet.cell_value(0, col)).replace(" ", "") for col in range(sheet.ncols)]

    def column(*keys: str) -> int | None:
        for index, title in enumerate(header):
            if any(key in title for key in keys):
                return index
        return None

    code_col = column("成份券代码", "ConstituentCode")
    name_col = column("成份券名称", "ConstituentName")
    date_col = column("日期", "Date")
    if code_col is None:
        return []

    rows: list[dict] = []
    for row_index in range(1, sheet.nrows):
        raw = sheet.cell_value(row_index, code_col)
        code = str(int(raw)).zfill(6) if isinstance(raw, float) else str(raw).strip()
        if len(code) != 6 or not code.isdigit():
            continue
        name = (
            re.sub(r"\s+", "", str(sheet.cell_value(row_index, name_col)))
            if name_col is not None
            else ""
        )
        in_date = ""
        if date_col is not None:
            stamp = str(sheet.cell_value(row_index, date_col)).strip()
            if len(stamp) == 8 and stamp.isdigit():
                in_date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
        rows.append({"code": code, "name": name, "inDate": in_date})
    return rows


def _fetch_csindex_constituents(index_code: str, timeout: float) -> list[dict]:
    request = urllib.request.Request(CSINDEX_CONS_URL.format(index=index_code), headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return parse_csindex_cons(response.read())


def _fetch_sina_constituents(index_code: str, timeout: float) -> list[dict]:
    """新浪「最新成份」分页兜底。注意：该分页有重复行，会漏掉一部分成分。"""
    first = _fetch_gbk(SINA_INDEX_CONS_URL.format(index=index_code), timeout=timeout)
    rows, pages = parse_index_constituents(first)
    for number in range(2, pages + 1):
        try:
            html = _fetch_gbk(
                SINA_INDEX_CONS_PAGE_URL.format(index=index_code, page=number),
                timeout=timeout,
                attempts=1,
            )
        except Exception as exc:  # noqa: BLE001 - 单页失败不影响整体
            logger.warning("成分页 %s 第 %d 页失败：%s", index_code, number, exc)
            continue
        rows.extend(parse_index_constituents(html)[0])
    return rows


def fetch_index_constituents(
    index_code: str,
    timeout: float = FETCH_TIMEOUT,
    ttl_hours: float | None = None,
) -> list[dict]:
    """抓指数最新成分股，带进程内缓存。返回 [{code, name, inDate}]。

    优先中证指数官网的成分 xls（单文件、名单完整）；拿不到时回退到新浪分页，
    后者有重复行、名单不完整，会在日志里告警。
    """
    key = str(index_code)
    ttl = float(ttl_hours if ttl_hours is not None else config.SCREENER_DCBP_CONS_TTL_HOURS)
    cached = _INDEX_CACHE.get(key)
    if cached and time.time() - cached[0] < ttl * 3600:
        return cached[1]

    source = "csindex"
    try:
        rows = _fetch_csindex_constituents(key, timeout)
    except ImportError:
        logger.warning("未安装 xlrd，无法解析中证成分 xls，改用新浪成分页（名单可能不完整）")
        rows = []
    except Exception as exc:  # noqa: BLE001 - 官方源不可用时回退
        logger.warning("中证成分文件 %s 获取失败，改用新浪成分页：%s", key, exc)
        rows = []
    if not rows:
        source = "sina"
        rows = _fetch_sina_constituents(key, timeout)

    unique: dict[str, dict] = {}
    for row in rows:
        unique.setdefault(row["code"], row)
    result = list(unique.values())

    expected = config.SCREENER_DCBP_INDEX_SIZES.get(key)
    if expected and len(result) < expected * 0.95:
        logger.warning(
            "指数 %s 成分股只取到 %d/%d 只（来源 %s），本轮选股范围可能不完整",
            key,
            len(result),
            expected,
            source,
        )
    if result:
        _INDEX_CACHE[key] = (time.time(), result)
    return result


# --------------------------------------------------------------------------- #
# 候选日线
# --------------------------------------------------------------------------- #
def _parse_eastmoney_bars(rows: Iterable[str]) -> list[dict]:
    bars: list[dict] = []
    for row in rows:
        parts = str(row).split(",")
        if len(parts) < 6:
            continue
        try:
            bar = {
                "date": parts[0][:10],
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": float(parts[5]),
            }
        except (TypeError, ValueError):
            continue
        if min(bar["open"], bar["close"], bar["high"], bar["low"]) <= 0:
            continue
        bar["high"] = max(bar["high"], bar["open"], bar["close"])
        bar["low"] = min(bar["low"], bar["open"], bar["close"])
        bars.append(bar)
    bars.sort(key=lambda item: item["date"])
    return bars


def _parse_tencent_bars(rows: Iterable[list]) -> list[dict]:
    bars: list[dict] = []
    for row in rows:
        if len(row) < 6:
            continue
        try:
            bar = {
                "date": str(row[0])[:10],
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                "volume": float(row[5]),
            }
        except (TypeError, ValueError):
            continue
        if min(bar["open"], bar["close"], bar["high"], bar["low"]) <= 0:
            continue
        bar["high"] = max(bar["high"], bar["open"], bar["close"])
        bar["low"] = min(bar["low"], bar["open"], bar["close"])
        bars.append(bar)
    bars.sort(key=lambda item: item["date"])
    return bars


def _parse_sina_bars(rows: Iterable[dict]) -> list[dict]:
    """新浪日线解析。注意：新浪的复权基准与东财不同，只作内存兜底，不入库。"""
    bars: list[dict] = []
    for row in rows:
        try:
            bar = {
                "date": str(row.get("day") or "")[:10],
                "open": float(row.get("open")),
                "high": float(row.get("high")),
                "low": float(row.get("low")),
                "close": float(row.get("close")),
                "volume": float(row.get("volume") or 0.0),
            }
        except (TypeError, ValueError):
            continue
        if len(bar["date"]) != 10 or min(
            bar["open"], bar["close"], bar["high"], bar["low"]
        ) <= 0:
            continue
        bar["high"] = max(bar["high"], bar["open"], bar["close"])
        bar["low"] = min(bar["low"], bar["open"], bar["close"])
        bars.append(bar)
    bars.sort(key=lambda item: item["date"])
    return bars


def fetch_bars(code: str, limit: int | None = None, timeout: float | None = None) -> dict:
    """抓单只候选股的前复权日线：东财优先，腾讯兜底。"""
    count = max(150, min(int(limit or config.SCREENER_KLINE_LIMIT), 520))
    timeout = float(timeout if timeout is not None else config.SCREENER_FETCH_TIMEOUT)
    errors: list[str] = []
    try:
        payload = _fetch_json(
            KLINE_URL.format(secid=secid_of(code), limit=count), timeout=timeout, attempts=1
        )
        data = payload.get("data") or {}
        bars = _parse_eastmoney_bars(data.get("klines") or [])
        if bars:
            return {"code": code, "name": str(data.get("name") or ""), "bars": bars, "source": "eastmoney"}
        errors.append("东财无数据")
    except Exception as exc:  # noqa: BLE001 - 降级到腾讯
        errors.append(f"东财：{exc}")
    try:
        symbol = f"{market_of(code).lower()}{code}"
        payload = _fetch_json(
            TENCENT_KLINE_URL.format(symbol=symbol, limit=count), timeout=timeout, attempts=1
        )
        node = (payload.get("data") or {}).get(symbol) or {}
        rows = node.get("qfqday") or node.get("day") or []
        bars = _parse_tencent_bars(rows)
        if bars:
            return {"code": code, "name": "", "bars": bars, "source": "tencent"}
        errors.append("腾讯无数据")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"腾讯：{exc}")
    # 第三来源：新浪（复权基准与东财不同，只在内存里用，不写进本地序列）
    try:
        symbol = f"{market_of(code).lower()}{code}"
        payload = _fetch_json(
            SINA_KLINE_URL.format(symbol=symbol, limit=count), timeout=timeout, attempts=1
        )
        bars = _parse_sina_bars(payload if isinstance(payload, list) else [])
        if bars:
            return {"code": code, "name": "", "bars": bars, "source": "sina", "memoryOnly": True}
        errors.append("新浪无数据")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"新浪：{exc}")
    return {"code": code, "name": "", "bars": [], "source": None, "error": "；".join(errors)}


def fetch_bars_batch(
    codes: Iterable[str],
    limit: int | None = None,
    workers: int | None = None,
    pause: float | None = None,
) -> dict[str, dict]:
    """并发抓取候选股日线。

    每个请求发起前先错开一小段时间：行情源对密集请求会直接断连，
    宁可慢一点，也不要整批失败。
    """
    items = [str(code) for code in codes]
    if not items:
        return {}
    pool_size = int(workers or config.SCREENER_WORKERS)
    wait = float(pause if pause is not None else config.SCREENER_REQUEST_PAUSE)
    threshold = int(config.SCREENER_FAIL_THRESHOLD)

    def _one(code: str) -> dict:
        if wait > 0:
            time.sleep(wait)
        return fetch_bars(code, limit)

    results: dict[str, dict] = {}
    failures = 0
    with ThreadPoolExecutor(max_workers=max(1, pool_size)) as pool:
        futures = [pool.submit(_one, code) for code in items]
        for future in as_completed(futures):
            payload = future.result()
            results[payload["code"]] = payload
            if not payload.get("bars"):
                failures += 1
                if failures >= threshold:
                    for pending in futures:
                        pending.cancel()
                    logger.warning(
                        "行情源连续失败 %d 次，判定为整体不可用，本轮剩余 %d 只不再抓取",
                        failures,
                        len(items) - len(results),
                    )
                    break
    return results


# --------------------------------------------------------------------------- #
# 财务指标（F10）
# --------------------------------------------------------------------------- #
def _f10_code(code: str) -> str:
    return f"{code}.{'SH' if str(code).startswith('6') else 'SZ'}"


def fetch_financials(
    code: str, size: int = 6, timeout: float = FETCH_TIMEOUT
) -> list[dict]:
    """抓 F10 主要财务指标：返回按报告期倒序的精简财务行。"""
    url = F10_URL.format(code=_f10_code(code), size=max(1, min(int(size), 12)))
    payload = _fetch_json(url, timeout=timeout, attempts=2)
    rows = ((payload.get("result") or {}).get("data")) or []
    reports: list[dict] = []
    for row in rows:
        reports.append(
            {
                "reportDate": str(row.get("REPORT_DATE") or "")[:10],
                "reportName": str(row.get("REPORT_DATE_NAME") or ""),
                "roe": _optional_number(row.get("ROEJQ")),
                "roic": _optional_number(row.get("ROIC")),
                "cashflowPerShare": _optional_number(row.get("MGJYXJJE")),
                "netCashOperate": _optional_number(row.get("NETCASH_OPERATE_PK")),
                "netProfit": _optional_number(row.get("PARENTNETPROFIT")),
                "revenue": _optional_number(row.get("TOTALOPERATEREVE")),
                "grossMargin": _optional_number(row.get("XSMLL")),
                "debtRatio": _optional_number(row.get("ZCFZL")),
            }
        )
    return reports


def fetch_financials_batch(
    codes: Iterable[str], workers: int | None = None, size: int = 6
) -> dict[str, list[dict]]:
    """并发抓取候选股财务指标；单只失败不影响整体。"""
    items = [str(code) for code in codes]
    if not items:
        return {}
    pool_size = int(workers or config.SCREENER_WORKERS)
    results: dict[str, list[dict]] = {}

    def _one(code: str) -> tuple[str, list[dict]]:
        try:
            return code, fetch_financials(code, size=size)
        except Exception as exc:  # noqa: BLE001
            logger.warning("财务指标获取失败 %s：%s", code, exc)
            return code, []

    with ThreadPoolExecutor(max_workers=max(1, pool_size)) as pool:
        for code, reports in pool.map(_one, items):
            results[code] = reports
    return results
