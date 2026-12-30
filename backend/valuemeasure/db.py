"""SQLite 持久层：观测值、同步任务、应用元数据。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

from .config import DB_PATH, ensure_dirs
from .store.kline_archive import KlineArchive, archive as kline_archive, is_archivable
from .utils.common import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    series_id  TEXT NOT NULL,
    obs_date   TEXT NOT NULL,
    value      REAL NOT NULL,
    source     TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (series_id, obs_date)
);
CREATE INDEX IF NOT EXISTS idx_observations_series_date
    ON observations (series_id, obs_date);

CREATE TABLE IF NOT EXISTS candles (
    series_id  TEXT NOT NULL,
    obs_date   TEXT NOT NULL,
    open       REAL NOT NULL,
    high       REAL NOT NULL,
    low        REAL NOT NULL,
    close      REAL NOT NULL,
    volume     REAL,
    source     TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (series_id, obs_date)
);
CREATE INDEX IF NOT EXISTS idx_candles_series_date
    ON candles (series_id, obs_date);

CREATE TABLE IF NOT EXISTS amv_stock_state (
    code         TEXT PRIMARY KEY,
    last_date    TEXT NOT NULL,
    active       REAL NOT NULL,
    float_shares REAL,
    close        REAL
);

CREATE TABLE IF NOT EXISTS amv_stock_state_history (
    code         TEXT NOT NULL,
    trade_date   TEXT NOT NULL,
    active       REAL NOT NULL,
    float_shares REAL,
    close        REAL,
    PRIMARY KEY (code, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_amv_state_history_date
    ON amv_stock_state_history (trade_date);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger     TEXT NOT NULL,
    status      TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    series      TEXT,
    points      INTEGER NOT NULL DEFAULT 0,
    message     TEXT,
    detail      TEXT
);

CREATE TABLE IF NOT EXISTS app_meta (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS track_groups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS track_items (
    code          TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    market        TEXT NOT NULL,
    currency      TEXT NOT NULL DEFAULT 'CNY',
    board         TEXT,
    group_id      INTEGER,
    thesis        TEXT,
    buy_low       REAL,
    buy_high      REAL,
    add_price     REAL,
    target1       REAL,
    target2       REAL,
    stop_price    REAL,
    plan_position REAL,
    position_pct  REAL,
    cost          REAL,
    status        TEXT NOT NULL DEFAULT 'watch',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS track_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    code       TEXT NOT NULL,
    event_date TEXT NOT NULL,
    action     TEXT NOT NULL,
    price      REAL,
    shares     REAL,
    note       TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_track_events_code
    ON track_events (code, event_date);

CREATE TABLE IF NOT EXISTS darkpool_daily (
    symbol              TEXT NOT NULL,
    trade_date          TEXT NOT NULL,
    total_volume        REAL NOT NULL DEFAULT 0,
    short_volume        REAL NOT NULL DEFAULT 0,
    short_exempt_volume REAL NOT NULL DEFAULT 0,
    source              TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE IF NOT EXISTS perp_daily (
    symbol     TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open       REAL NOT NULL DEFAULT 0,
    high       REAL NOT NULL DEFAULT 0,
    low        REAL NOT NULL DEFAULT 0,
    close      REAL NOT NULL DEFAULT 0,
    volume     REAL NOT NULL DEFAULT 0,
    source     TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);

-- 序列同步状态：记录每个标的的覆盖区间、最后成功时间、最后错误与退避时间
CREATE TABLE IF NOT EXISTS series_state (
    series_id       TEXT PRIMARY KEY,
    source          TEXT,
    rows            INTEGER NOT NULL DEFAULT 0,
    first_date      TEXT,
    last_date       TEXT,
    last_success_at TEXT,
    last_attempt_at TEXT,
    last_error      TEXT,
    next_retry_at   TEXT,
    fail_count      INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'unknown',
    note            TEXT,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_series_state_status ON series_state (status);

-- 数据隔离区：抓回来但不可信 / 不合法的行留档，不污染主表，也不丢证据
CREATE TABLE IF NOT EXISTS bar_quarantine (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id  TEXT NOT NULL,
    obs_date   TEXT NOT NULL,
    payload    TEXT,
    reason     TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bar_quarantine_series ON bar_quarantine (series_id, obs_date);

-- 回测运行记录：参数 + 结论 + 数据指纹，保证结果可复现
CREATE TABLE IF NOT EXISTS backtest_runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    params     TEXT NOT NULL,
    summary    TEXT NOT NULL,
    snapshot   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_backtest_runs_created ON backtest_runs (created_at);

-- 分时（1 分钟）落库：在线源最多只有 5 天窗口，落库后才能回看任意往日
CREATE TABLE IF NOT EXISTS intraday_bars (
    series_id  TEXT NOT NULL,
    obs_date   TEXT NOT NULL,
    minute     TEXT NOT NULL,
    open       REAL NOT NULL,
    high       REAL NOT NULL,
    low        REAL NOT NULL,
    close      REAL NOT NULL,
    volume     REAL NOT NULL DEFAULT 0,
    amount     REAL NOT NULL DEFAULT 0,
    avg        REAL,
    source     TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (series_id, obs_date, minute)
);
CREATE INDEX IF NOT EXISTS idx_intraday_bars_date
    ON intraday_bars (series_id, obs_date);

-- 分时按日汇总：记录每个标的每天的分时是否完整、来源与抓取时间
CREATE TABLE IF NOT EXISTS intraday_sessions (
    series_id   TEXT NOT NULL,
    obs_date    TEXT NOT NULL,
    bars        INTEGER NOT NULL DEFAULT 0,
    pre_close   REAL,
    source      TEXT NOT NULL,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (series_id, obs_date)
);
CREATE INDEX IF NOT EXISTS idx_intraday_sessions_date
    ON intraday_sessions (obs_date);

-- 全 A 每日快照：选股粗筛与「市场整体方向」的输入
CREATE TABLE IF NOT EXISTS stock_daily_snapshot (
    trade_date TEXT NOT NULL,
    code       TEXT NOT NULL,
    name       TEXT,
    board      TEXT,
    close      REAL,
    change_pct REAL,
    amount     REAL,
    turnover   REAL,
    pe         REAL,
    pb         REAL,
    float_cap  REAL,
    total_cap  REAL,
    return60   REAL,
    return_ytd REAL,
    roe        REAL,
    net_profit REAL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (trade_date, code)
);
CREATE INDEX IF NOT EXISTS idx_stock_snapshot_code
    ON stock_daily_snapshot (code, trade_date);

-- 财务指标缓存：F10 主要财务指标，ROI / 现金流选股用
CREATE TABLE IF NOT EXISTS stock_fundamentals (
    code               TEXT NOT NULL,
    report_date        TEXT NOT NULL,
    report_name        TEXT,
    roe                REAL,
    roic               REAL,
    cashflow_per_share REAL,
    net_cash_operate  REAL,
    net_profit         REAL,
    revenue            REAL,
    gross_margin       REAL,
    debt_ratio         REAL,
    source             TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    PRIMARY KEY (code, report_date)
);

-- 选股运行记录：每次筛选用的规则参数与结论
CREATE TABLE IF NOT EXISTS screener_runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind       TEXT NOT NULL,
    status     TEXT NOT NULL,
    as_of      TEXT,
    params     TEXT,
    summary    TEXT,
    message    TEXT
);
CREATE INDEX IF NOT EXISTS idx_screener_runs_kind ON screener_runs (kind, id);

-- 选股结果：命中的标的 + 触发原因，可回溯
CREATE TABLE IF NOT EXISTS screener_results (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id            INTEGER NOT NULL,
    kind              TEXT NOT NULL,
    code              TEXT NOT NULL,
    name              TEXT,
    market            TEXT,
    board             TEXT,
    close             REAL,
    change_pct        REAL,
    amount            REAL,
    turnover          REAL,
    float_cap         REAL,
    return60          REAL,
    roe               REAL,
    roic              REAL,
    cashflow_periods  INTEGER,
    base              REAL,
    trend             REAL,
    j                 REAL,
    distance_pct      REAL,
    score             REAL,
    tags              TEXT,
    reason            TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_screener_results_run
    ON screener_results (kind, run_id, score DESC);
"""


class Database:
    """轻量 SQLite 封装。

    每次操作独立连接（SQLite 连接不能跨线程共享），写操作加进程内锁，
    并依赖 WAL 模式保证读写并发。
    """

    def __init__(self, path: str | Path = DB_PATH, archive=None):
        self.path = Path(path)
        # K 线长期归档：目录默认跟随数据库（同一个 data 目录），测试库自动隔离
        self.archive = (
            archive
            if archive is not None
            else KlineArchive(root=Path(self.path).parent / "klines")
        )
        self._write_lock = threading.Lock()
        self._initialized = False

    # ------------------------------------------------------------------ #
    # 基础设施
    # ------------------------------------------------------------------ #
    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=20)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 8000")
        return connection

    @contextmanager
    def session(self):
        """带自动提交 / 回滚 / 关闭的连接上下文，避免 SQLite 句柄泄漏。"""
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        if self._initialized:
            return
        ensure_dirs()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._write_lock, self.session() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.executescript(SCHEMA)
            # 旧库补列：成交量是 S1 放量分的输入，必须持久化
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(candles)").fetchall()
            }
            if "volume" not in columns:
                connection.execute("ALTER TABLE candles ADD COLUMN volume REAL")
            item_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(track_items)").fetchall()
            }
            if "group_id" not in item_columns:
                connection.execute("ALTER TABLE track_items ADD COLUMN group_id INTEGER")
            # 旧库补列：失败计数用于失败冷却（退避）
            state_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(series_state)").fetchall()
            }
            if "fail_count" not in state_columns:
                connection.execute(
                    "ALTER TABLE series_state ADD COLUMN fail_count INTEGER NOT NULL DEFAULT 0"
                )
        self._initialized = True
        self._maybe_backfill_archive()

    def _maybe_backfill_archive(self) -> None:
        """首次启动把 SQLite 里的现有 K 线回填进文件档案（只做一次）。"""
        try:
            if self.get_meta("archive_backfilled_at"):
                return
            result = self.backfill_archive()
            if result.get("rows"):
                import logging

                logging.getLogger("valuemeasure.db").info(
                    "K 线归档回填完成：%s 个序列 / %s 根",
                    result.get("series"),
                    result.get("rows"),
                )
        except Exception:  # noqa: BLE001 - 回填失败不影响启动
            pass

    # ------------------------------------------------------------------ #
    # 观测值
    # ------------------------------------------------------------------ #
    def upsert_many(self, series_id: str, points: Iterable[tuple[str, float]], source: str) -> int:
        rows = []
        stamp = now_iso()
        for obs_date, value in points:
            if value is None:
                continue
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                continue
            if not (-1e12 < numeric < 1e12):
                continue
            rows.append((series_id, str(obs_date)[:10], numeric, source, stamp))
        if not rows:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO observations (series_id, obs_date, value, source, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (series_id, obs_date) DO UPDATE SET
                    value = excluded.value,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return len(rows)

    def replace_series(self, series_id: str, points: Iterable[tuple[str, float]], source: str) -> int:
        with self._write_lock, self.session() as connection:
            connection.execute("DELETE FROM observations WHERE series_id = ?", (series_id,))
        return self.upsert_many(series_id, points, source)

    def purge_source(self, series_id: str, source: str) -> int:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "DELETE FROM observations WHERE series_id = ? AND source = ?",
                (series_id, source),
            )
            return cursor.rowcount or 0

    def history(self, series_id: str, start: str | None = None) -> list[tuple[str, float]]:
        query = "SELECT obs_date, value FROM observations WHERE series_id = ?"
        params: list[object] = [series_id]
        if start:
            query += " AND obs_date >= ?"
            params.append(start)
        query += " ORDER BY obs_date ASC"
        with self.session() as connection:
            rows = connection.execute(query, params).fetchall()
        return [(row["obs_date"], float(row["value"])) for row in rows]

    # ------------------------------------------------------------------ #
    # OHLC K 线
    # ------------------------------------------------------------------ #
    def upsert_candles(
        self,
        series_id: str,
        rows: Iterable[tuple],
        source: str,
    ) -> int:
        records = []
        archive_rows = []
        stamp = now_iso()
        for row in rows:
            values = tuple(row)
            if len(values) >= 6:
                day, open_, high, low, close, volume = values[:6]
            else:
                day, open_, high, low, close = values[:5]
                volume = 0.0
            try:
                open_v = float(open_)
                high_v = float(high)
                low_v = float(low)
                close_v = float(close)
                volume_v = max(0.0, float(volume or 0.0))
            except (TypeError, ValueError):
                continue
            if min(open_v, high_v, low_v, close_v) <= 0:
                continue
            high_v = max(high_v, open_v, close_v)
            low_v = min(low_v, open_v, close_v)
            records.append(
                (series_id, str(day)[:10], open_v, high_v, low_v, close_v, volume_v, source, stamp)
            )
            archive_rows.append(
                (str(day)[:10], open_v, high_v, low_v, close_v, volume_v, source)
            )
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO candles (series_id, obs_date, open, high, low, close, volume, source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (series_id, obs_date) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                records,
            )
        # 双写归档：SQLite 是热数据，文件档案才是长期资产
        # 只有真实行情源进档案，演示序列与测试数据一律排除
        if is_archivable(source):
            try:
                self.archive.write_bars(series_id, archive_rows, source)
            except Exception:  # noqa: BLE001 - 归档失败不能影响热数据
                pass
        return len(records)

    def replace_candles(
        self,
        series_id: str,
        rows: Iterable[tuple[str, float, float, float, float]],
        source: str,
    ) -> int:
        with self._write_lock, self.session() as connection:
            connection.execute("DELETE FROM candles WHERE series_id = ?", (series_id,))
        return self.upsert_candles(series_id, rows, source)

    def candles(
        self,
        series_id: str,
        start: str | None = None,
        end: str | None = None,
    ) -> list[dict]:
        query = (
            "SELECT obs_date, open, high, low, close, volume, source FROM candles WHERE series_id = ?"
        )
        params: list[object] = [series_id]
        if start:
            query += " AND obs_date >= ?"
            params.append(start)
        if end:
            query += " AND obs_date <= ?"
            params.append(end)
        query += " ORDER BY obs_date ASC"
        with self.session() as connection:
            rows = connection.execute(query, params).fetchall()
        return [
            {
                "date": row["obs_date"],
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"] or 0),
                "source": row["source"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # K 线长期归档（文件档案：与 SQLite 热数据并存，可独立管理与统计）
    # ------------------------------------------------------------------ #
    def archive_candles(
        self, series_id: str, start: str | None = None, end: str | None = None
    ) -> list[dict]:
        """归档目录里的 K 线（跨年份拼接，按日期升序）。"""
        return self.archive.read_bars(series_id, start, end)

    def archive_coverage(self, series_id: str) -> dict:
        return self.archive.coverage(series_id)

    def archive_series(self) -> list[dict]:
        return self.archive.series()

    def archive_status(self) -> dict:
        return self.archive.status()

    def archive_stats(self, series_id: str, year: str | None = None) -> dict:
        return self.archive.stats(series_id, year)

    def archive_export_csv(self, series_id: str) -> str:
        return self.archive.export_csv(series_id)

    def backfill_archive(self) -> dict:
        """把 SQLite 里已有的 K 线一次性回填进文件档案。"""
        with self.session() as connection:
            rows = connection.execute(
                "SELECT series_id, obs_date, open, high, low, close, volume, source "
                "FROM candles ORDER BY series_id, obs_date"
            ).fetchall()
        grouped: dict[str, list[tuple]] = {}
        for row in rows:
            source = str(row["source"] or "")
            if not is_archivable(source):
                continue
            grouped.setdefault(str(row["series_id"]), []).append(
                (
                    str(row["obs_date"]),
                    float(row["open"]),
                    float(row["high"]),
                    float(row["low"]),
                    float(row["close"]),
                    float(row["volume"] or 0.0),
                    source,
                )
            )
        total = 0
        for series_id, items in grouped.items():
            result = self.archive.write_bars(series_id, items)
            total += int(result.get("rows") or 0)
        self.set_meta("archive_backfilled_at", now_iso())
        return {"series": len(grouped), "rows": total}

    def candles_for_backtest(self, series_id: str) -> list[dict]:
        """回测取数：归档历史 + SQLite 热数据合并（同一日期以热数据为准）。"""
        merged = {row["date"]: row for row in self.archive.read_bars(series_id)}
        for row in self.candles(series_id):
            merged[row["date"]] = row
        return [merged[day] for day in sorted(merged)]

    # ------------------------------------------------------------------ #
    # 美股场外（暗盘）日数据
    # ------------------------------------------------------------------ #
    def replace_darkpool(self, symbol: str, rows: Iterable[dict], source: str) -> int:
        """整体替换某只美股的场外（暗盘）日数据。rows 为 darkpool.fetch_daily 的结果。"""
        code = str(symbol or "").strip().upper()
        stamp = now_iso()
        records = []
        for row in rows:
            day = str(row.get("date") or "")[:10]
            if not day:
                continue
            try:
                total = max(0.0, float(row.get("total_volume") or 0.0))
                short = max(0.0, float(row.get("short_volume") or 0.0))
                exempt = max(0.0, float(row.get("short_exempt_volume") or 0.0))
            except (TypeError, ValueError):
                continue
            records.append((code, day, total, short, exempt, source, stamp))
        with self._write_lock, self.session() as connection:
            connection.execute("DELETE FROM darkpool_daily WHERE symbol = ?", (code,))
            if records:
                connection.executemany(
                    """
                    INSERT INTO darkpool_daily (
                        symbol, trade_date, total_volume, short_volume,
                        short_exempt_volume, source, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (symbol, trade_date) DO UPDATE SET
                        total_volume = excluded.total_volume,
                        short_volume = excluded.short_volume,
                        short_exempt_volume = excluded.short_exempt_volume,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                    """,
                    records,
                )
        return len(records)

    def darkpool_rows(self, symbol: str) -> list[dict]:
        code = str(symbol or "").strip().upper()
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT trade_date, total_volume, short_volume, short_exempt_volume,
                       source, updated_at
                FROM darkpool_daily
                WHERE symbol = ?
                ORDER BY trade_date ASC
                """,
                (code,),
            ).fetchall()
        return [
            {
                "date": row["trade_date"],
                "total_volume": float(row["total_volume"] or 0),
                "short_volume": float(row["short_volume"] or 0),
                "short_exempt_volume": float(row["short_exempt_volume"] or 0),
                "source": row["source"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # 24 小时永续合约（暗盘）日 K
    # ------------------------------------------------------------------ #
    def replace_perp_daily(self, symbol: str, rows: Iterable[dict], source: str) -> int:
        code = str(symbol or "").strip().upper()
        stamp = now_iso()
        records = []
        for row in rows:
            day = str(row.get("date") or "")[:10]
            if not day:
                continue
            try:
                open_v = float(row.get("open"))
                high = float(row.get("high"))
                low = float(row.get("low"))
                close = float(row.get("close"))
                volume = max(0.0, float(row.get("volume") or 0.0))
            except (TypeError, ValueError):
                continue
            if min(open_v, high, low, close) <= 0:
                continue
            records.append((code, day, open_v, high, low, close, volume, source, stamp))
        with self._write_lock, self.session() as connection:
            connection.execute("DELETE FROM perp_daily WHERE symbol = ?", (code,))
            if records:
                connection.executemany(
                    """
                    INSERT INTO perp_daily (
                        symbol, trade_date, open, high, low, close, volume, source, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (symbol, trade_date) DO UPDATE SET
                        open = excluded.open,
                        high = excluded.high,
                        low = excluded.low,
                        close = excluded.close,
                        volume = excluded.volume,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                    """,
                    records,
                )
        return len(records)

    def perp_daily_rows(self, symbol: str) -> list[dict]:
        code = str(symbol or "").strip().upper()
        with self.session() as connection:
            rows = connection.execute(
                """
                SELECT trade_date, open, high, low, close, volume, source, updated_at
                FROM perp_daily
                WHERE symbol = ?
                ORDER BY trade_date ASC
                """,
                (code,),
            ).fetchall()
        return [
            {
                "date": row["trade_date"],
                "open": float(row["open"] or 0),
                "high": float(row["high"] or 0),
                "low": float(row["low"] or 0),
                "close": float(row["close"] or 0),
                "volume": float(row["volume"] or 0),
                "source": row["source"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # 0AMV 每日同步的逐股活跃筹码状态
    # ------------------------------------------------------------------ #
    def amv_states(self) -> dict[str, dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT code, last_date, active, float_shares, close FROM amv_stock_state"
            ).fetchall()
        return {
            row["code"]: {
                "date": row["last_date"],
                "active": float(row["active"]),
                "float_shares": float(row["float_shares"] or 0),
                "close": float(row["close"] or 0),
            }
            for row in rows
        }

    def amv_states_before(self, day: str) -> dict[str, dict]:
        """返回严格早于 day 的最近一个交易日逐股活跃筹码状态。

        优先读逐日历史表；旧库还没有历史时退回当前状态表中 last_date 早于
        day 的记录，保证升级后首次同步仍能沿用上一交易日状态。
        """
        target_day = str(day)[:10]
        with self.session() as connection:
            latest = connection.execute(
                "SELECT MAX(trade_date) AS day FROM amv_stock_state_history WHERE trade_date < ?",
                (target_day,),
            ).fetchone()
            history_day = latest["day"] if latest else None
            if history_day:
                rows = connection.execute(
                    """
                    SELECT code, trade_date, active, float_shares, close
                    FROM amv_stock_state_history
                    WHERE trade_date = ?
                    """,
                    (history_day,),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT code, last_date AS trade_date, active, float_shares, close
                    FROM amv_stock_state
                    WHERE last_date < ?
                    """,
                    (target_day,),
                ).fetchall()
        return {
            row["code"]: {
                "date": row["trade_date"],
                "active": float(row["active"]),
                "float_shares": float(row["float_shares"] or 0),
                "close": float(row["close"] or 0),
            }
            for row in rows
        }

    def amv_state_latest_date(self) -> str | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT MAX(last_date) AS day FROM amv_stock_state"
            ).fetchone()
        return row["day"] if row and row["day"] else None

    def replace_amv_state_history(
        self,
        day: str,
        rows: Iterable[tuple[str, str, float, float, float]],
    ) -> int:
        """按交易日整体替换逐股状态历史（同日重算不会污染后续日期）。"""
        target_day = str(day)[:10]
        records = [
            (str(code), target_day, float(active), float(float_shares), float(close))
            for code, _day, active, float_shares, close in rows
        ]
        with self._write_lock, self.session() as connection:
            connection.execute(
                "DELETE FROM amv_stock_state_history WHERE trade_date = ?",
                (target_day,),
            )
            if records:
                connection.executemany(
                    """
                    INSERT INTO amv_stock_state_history
                        (code, trade_date, active, float_shares, close)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (code, trade_date) DO UPDATE SET
                        active = excluded.active,
                        float_shares = excluded.float_shares,
                        close = excluded.close
                    """,
                    records,
                )
        return len(records)

    def upsert_amv_states(
        self,
        rows: Iterable[tuple[str, str, float, float, float]],
    ) -> int:
        records = [
            (str(code), str(day)[:10], float(active), float(float_shares), float(close))
            for code, day, active, float_shares, close in rows
        ]
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO amv_stock_state (code, last_date, active, float_shares, close)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (code) DO UPDATE SET
                    last_date = excluded.last_date,
                    active = excluded.active,
                    float_shares = excluded.float_shares,
                    close = excluded.close
                """,
                records,
            )
        return len(records)

    # ------------------------------------------------------------------ #
    # 长期跟踪：标的与执行记录
    # ------------------------------------------------------------------ #
    TRACK_COLUMNS = (
        "code",
        "name",
        "market",
        "currency",
        "board",
        "group_id",
        "thesis",
        "buy_low",
        "buy_high",
        "add_price",
        "target1",
        "target2",
        "stop_price",
        "plan_position",
        "position_pct",
        "cost",
        "status",
    )

    def track_items(self) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM track_items ORDER BY rowid ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ #
    # 跟踪分组
    # ------------------------------------------------------------------ #
    def track_groups(self) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM track_groups ORDER BY sort ASC, id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def track_group(self, group_id: int) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM track_groups WHERE id = ?", (int(group_id),)
            ).fetchone()
        return dict(row) if row else None

    def create_track_group(self, name: str) -> dict:
        with self._write_lock, self.session() as connection:
            row = connection.execute("SELECT COALESCE(MAX(sort), 0) + 1 AS next FROM track_groups").fetchone()
            cursor = connection.execute(
                "INSERT INTO track_groups (name, sort, created_at) VALUES (?, ?, ?)",
                (str(name), int(row["next"]), now_iso()),
            )
            group_id = int(cursor.lastrowid)
        return self.track_group(group_id) or {"id": group_id, "name": name, "sort": 0}

    def rename_track_group(self, group_id: int, name: str) -> dict | None:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "UPDATE track_groups SET name = ? WHERE id = ?", (str(name), int(group_id))
            )
        return self.track_group(group_id) if cursor.rowcount else None

    def delete_track_group(self, group_id: int) -> bool:
        with self._write_lock, self.session() as connection:
            connection.execute(
                "UPDATE track_items SET group_id = NULL WHERE group_id = ?", (int(group_id),)
            )
            cursor = connection.execute(
                "DELETE FROM track_groups WHERE id = ?", (int(group_id),)
            )
        return bool(cursor.rowcount)

    def set_track_item_group(self, code: str, group_id: int | None) -> bool:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "UPDATE track_items SET group_id = ?, updated_at = ? WHERE code = ?",
                (group_id, now_iso(), str(code)),
            )
        return bool(cursor.rowcount)

    def track_item(self, code: str) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM track_items WHERE code = ?", (str(code),)
            ).fetchone()
        return dict(row) if row else None

    def upsert_track_item(self, payload: dict) -> dict:
        stamp = now_iso()
        record: dict = {key: payload.get(key) for key in self.TRACK_COLUMNS}
        record["code"] = str(record["code"])
        record["name"] = str(record.get("name") or record["code"])
        record["market"] = str(record.get("market") or "SH")
        record["currency"] = str(record.get("currency") or "CNY")
        record["status"] = str(record.get("status") or "watch")
        record["created_at"] = payload.get("created_at") or stamp
        record["updated_at"] = stamp
        columns = (*self.TRACK_COLUMNS, "created_at", "updated_at")
        placeholders = ", ".join("?" for _ in columns)
        updates = ", ".join(
            f"{column}=excluded.{column}"
            for column in columns
            if column not in {"code", "created_at"}
        )
        with self._write_lock, self.session() as connection:
            connection.execute(
                f"INSERT INTO track_items ({', '.join(columns)}) VALUES ({placeholders}) "
                f"ON CONFLICT (code) DO UPDATE SET {updates}",
                [record.get(column) for column in columns],
            )
        saved = self.track_item(record["code"])
        return saved or record

    def delete_track_item(self, code: str) -> bool:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute("DELETE FROM track_items WHERE code = ?", (str(code),))
            connection.execute("DELETE FROM track_events WHERE code = ?", (str(code),))
        return bool(cursor.rowcount)

    def track_events(self, code: str | None = None, limit: int = 200) -> list[dict]:
        query = "SELECT * FROM track_events"
        params: list[object] = []
        if code:
            query += " WHERE code = ?"
            params.append(str(code))
        query += " ORDER BY event_date DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self.session() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def track_event(self, event_id: int) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM track_events WHERE id = ?", (int(event_id),)
            ).fetchone()
        return dict(row) if row else None

    def add_track_event(self, payload: dict) -> dict:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "INSERT INTO track_events (code, event_date, action, price, shares, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(payload.get("code")),
                    str(payload.get("event_date"))[:10],
                    str(payload.get("action") or "观察"),
                    payload.get("price"),
                    payload.get("shares"),
                    payload.get("note"),
                    now_iso(),
                ),
            )
            event_id = int(cursor.lastrowid)
        return self.track_event(event_id) or {}

    def delete_track_event(self, event_id: int) -> bool:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute("DELETE FROM track_events WHERE id = ?", (int(event_id),))
        return bool(cursor.rowcount)

    def latest(self, series_id: str) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT obs_date, value, source FROM observations WHERE series_id = ? "
                "ORDER BY obs_date DESC LIMIT 1",
                (series_id,),
            ).fetchone()
        if not row:
            return None
        return {"date": row["obs_date"], "value": float(row["value"]), "source": row["source"]}

    def count(self, series_id: str | None = None) -> int:
        query = "SELECT COUNT(*) AS n FROM observations"
        params: tuple = ()
        if series_id:
            query += " WHERE series_id = ?"
            params = (series_id,)
        with self.session() as connection:
            return int(connection.execute(query, params).fetchone()["n"])

    def coverage(self) -> dict[str, dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT series_id, COUNT(*) AS n, MIN(obs_date) AS first_date, "
                "MAX(obs_date) AS last_date FROM observations GROUP BY series_id"
            ).fetchall()
            latest_rows = connection.execute(
                """
                SELECT o.series_id, o.source
                FROM observations o
                JOIN (
                    SELECT series_id, MAX(obs_date) AS last_date
                    FROM observations GROUP BY series_id
                ) m ON m.series_id = o.series_id AND m.last_date = o.obs_date
                """
            ).fetchall()
            source_rows = connection.execute(
                "SELECT series_id, source, COUNT(*) AS n FROM observations GROUP BY series_id, source"
            ).fetchall()
        latest_source = {row["series_id"]: row["source"] for row in latest_rows}
        sources: dict[str, dict[str, int]] = {}
        for row in source_rows:
            sources.setdefault(row["series_id"], {})[row["source"]] = int(row["n"])
        result: dict[str, dict] = {}
        for row in rows:
            series_id = row["series_id"]
            result[series_id] = {
                "count": int(row["n"]),
                "first": row["first_date"],
                "last": row["last_date"],
                "source": latest_source.get(series_id, "unknown"),
                "sources": sources.get(series_id, {}),
            }
        return result

    # ------------------------------------------------------------------ #
    # 同步任务
    # ------------------------------------------------------------------ #
    def create_sync_run(self, trigger: str, series: Sequence[str]) -> int:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "INSERT INTO sync_runs (trigger, status, started_at, series) VALUES (?, ?, ?, ?)",
                (trigger, "running", now_iso(), ",".join(series)),
            )
            return int(cursor.lastrowid)

    def finish_sync_run(
        self,
        run_id: int,
        *,
        status: str,
        points: int = 0,
        message: str = "",
        detail: dict | None = None,
    ) -> None:
        with self._write_lock, self.session() as connection:
            connection.execute(
                "UPDATE sync_runs SET status = ?, finished_at = ?, points = ?, message = ?, detail = ? "
                "WHERE id = ?",
                (
                    status,
                    now_iso(),
                    points,
                    message,
                    json.dumps(detail, ensure_ascii=False) if detail is not None else None,
                    run_id,
                ),
            )

    def latest_sync_run(self) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def recent_sync_runs(self, limit: int = 10) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ #
    # 元数据
    # ------------------------------------------------------------------ #
    # ------------------------------------------------------------------ #
    # 分时（1 分钟）落库
    # ------------------------------------------------------------------ #
    def upsert_intraday_bars(
        self,
        series_id: str,
        day: str,
        bars: Iterable[dict],
        source: str,
        pre_close: float | None = None,
    ) -> int:
        """把某一天的分时写入库中（按分钟点 upsert，同一分钟可被刷新）。"""
        key = str(series_id)
        target_day = str(day)[:10]
        records = []
        stamp = now_iso()
        for bar in bars:
            minute = str(bar.get("time") or "")[:5]
            if len(minute) != 5 or minute[2] != ":":
                continue
            try:
                close_v = float(bar.get("close") or 0.0)
                open_v = float(bar.get("open") or close_v)
                high_v = float(bar.get("high") or close_v)
                low_v = float(bar.get("low") or close_v)
            except (TypeError, ValueError):
                continue
            if close_v <= 0:
                continue
            avg = bar.get("avg")
            records.append(
                (
                    key,
                    target_day,
                    minute,
                    open_v,
                    max(high_v, open_v, close_v),
                    min(low_v, open_v, close_v),
                    close_v,
                    max(0.0, float(bar.get("volume") or 0.0)),
                    max(0.0, float(bar.get("amount") or 0.0)),
                    float(avg) if avg is not None else None,
                    str(source),
                    stamp,
                )
            )
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO intraday_bars (
                    series_id, obs_date, minute, open, high, low, close,
                    volume, amount, avg, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (series_id, obs_date, minute) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    amount = excluded.amount,
                    avg = excluded.avg,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                records,
            )
        with self._write_lock, self.session() as connection:
            connection.execute(
                """
                INSERT INTO intraday_sessions (series_id, obs_date, bars, pre_close, source, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (series_id, obs_date) DO UPDATE SET
                    bars = excluded.bars,
                    pre_close = excluded.pre_close,
                    source = excluded.source,
                    fetched_at = excluded.fetched_at
                """,
                (
                    key,
                    target_day,
                    len(records),
                    float(pre_close) if pre_close else None,
                    str(source),
                    stamp,
                ),
            )
        return len(records)

    def intraday_dates(self, series_id: str) -> list[str]:
        """本地已落库的分时交易日（倒序，最新在前）。"""
        with self.session() as connection:
            rows = connection.execute(
                "SELECT DISTINCT obs_date FROM intraday_bars WHERE series_id = ? "
                "ORDER BY obs_date DESC",
                (str(series_id),),
            ).fetchall()
        return [row["obs_date"] for row in rows]

    def intraday_session(
        self,
        series_id: str,
        day: str,
    ) -> dict | None:
        """读取某一天已落库的分时。"""
        key = str(series_id)
        target_day = str(day)[:10]
        with self.session() as connection:
            rows = connection.execute(
                "SELECT minute, open, high, low, close, volume, amount, avg "
                "FROM intraday_bars WHERE series_id = ? AND obs_date = ? ORDER BY minute ASC",
                (key, target_day),
            ).fetchall()
            meta = connection.execute(
                "SELECT pre_close, source, fetched_at FROM intraday_sessions "
                "WHERE series_id = ? AND obs_date = ?",
                (key, target_day),
            ).fetchone()
        if not rows:
            return None
        return {
            "date": target_day,
            "preClose": float(meta["pre_close"]) if meta and meta["pre_close"] else 0.0,
            "preCloseExact": bool(meta and meta["pre_close"]),
            "source": meta["source"] if meta else "local",
            "fetchedAt": meta["fetched_at"] if meta else None,
            "bars": [
                {
                    "time": row["minute"],
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"] or 0),
                    "amount": float(row["amount"] or 0),
                    "avg": float(row["avg"]) if row["avg"] is not None else float(row["close"]),
                }
                for row in rows
            ],
        }

    def intraday_local_coverage(self) -> dict[str, list[str]]:
        """所有标的本地已落库的分时交易日。"""
        with self.session() as connection:
            rows = connection.execute(
                "SELECT series_id, obs_date FROM intraday_bars "
                "GROUP BY series_id, obs_date ORDER BY series_id, obs_date DESC"
            ).fetchall()
        coverage: dict[str, list[str]] = {}
        for row in rows:
            coverage.setdefault(row["series_id"], []).append(row["obs_date"])
        return coverage

    def get_meta(self, key: str) -> str | None:
        with self.session() as connection:
            row = connection.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._write_lock, self.session() as connection:
            connection.execute(
                "INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, now_iso()),
            )

    # ------------------------------------------------------------------ #
    # 日线增量合并 + 异常隔离
    #
    # 设计动机：行情源随时可能被拒（东财 Remote end closed connection），
    # 此时任何「整体替换」都会把已经落库的历史抹掉。因此：
    #   * 新抓到的数据一律「合并」而不是「替换」，历史只增不减；
    #   * 只在最近 revision_window 根内允许改写旧值（前复权价会随除权调整），
    #     更深的历史保持原样，保证回测结果可复现；
    #   * 不合法 / 单位错误（百倍量级）的行进 bar_quarantine 隔离区留档，
    #     既不污染主表，也不丢证据。
    # ------------------------------------------------------------------ #
    @staticmethod
    def _bar_quarantine_reason(values: tuple) -> str | None:
        """校验一行 K 线，返回不合法原因；合法则返回 None。"""
        if len(values) >= 6:
            day, open_, high, low, close, volume = values[:6]
        else:
            day, open_, high, low, close = values[:5]
            volume = 0.0
        try:
            day_text = str(day)[:10]
            open_v = float(open_)
            high_v = float(high)
            low_v = float(low)
            close_v = float(close)
            volume_v = float(volume or 0.0)
        except (TypeError, ValueError):
            return "数值无法解析"
        if len(day_text) != 10 or day_text[4] != "-" or day_text[7] != "-":
            return f"日期格式异常：{day_text!r}"
        if min(open_v, high_v, low_v, close_v) <= 0:
            return "价格非正"
        if high_v < max(open_v, close_v) or low_v > min(open_v, close_v):
            return "高低价区间不自洽"
        if volume_v < 0:
            return "成交量为负"
        return None

    def merge_candles(
        self,
        series_id: str,
        rows: Iterable[tuple],
        source: str,
        *,
        revision_window: int = 120,
    ) -> dict:
        """把新抓到的日线增量合并进 candles 表。

        返回 {"inserted", "updated", "kept", "quarantined", "rows",
        "firstDate", "lastDate"}：
          inserted   = 新增的交易日；
          updated   = 改写窗口内被刷新的已有交易日；
          kept      = 因超出改写窗口而保留旧值的历史行；
          quarantined = 进隔离区的异常行数。
        """
        key = str(series_id)
        stamp = now_iso()
        input_rows = [tuple(row) for row in rows]
        to_write: list[tuple] = []
        bad: list[tuple[str, str, str]] = []
        inserted = 0
        updated = 0
        kept = 0

        with self.session() as connection:
            existing_rows = connection.execute(
                "SELECT obs_date FROM candles WHERE series_id = ? ORDER BY obs_date DESC",
                (key,),
            ).fetchall()
        existing_dates = {row["obs_date"] for row in existing_rows}
        window_start = (
            existing_rows[int(max(1, revision_window)) - 1]["obs_date"]
            if len(existing_rows) >= int(max(1, revision_window))
            else None
        )

        for row in input_rows:
            values = tuple(row)
            reason = self._bar_quarantine_reason(values)
            if reason is not None:
                day = str(values[0])[:10] if values else ""
                bad.append((day, reason, json.dumps(values, ensure_ascii=False, default=str)))
                continue
            if len(values) >= 6:
                day, open_, high, low, close, volume = values[:6]
            else:
                day, open_, high, low, close = values[:5]
                volume = 0.0
            day_text = str(day)[:10]
            if day_text in existing_dates:
                if window_start is not None and day_text < window_start:
                    # 超出改写窗口：保留旧值，避免复权因子变化把深层历史改写
                    kept += 1
                    continue
                updated += 1
            else:
                inserted += 1
            to_write.append(
                (
                    key,
                    day_text,
                    float(open_),
                    float(high),
                    float(low),
                    float(close),
                    max(0.0, float(volume or 0.0)),
                    source,
                    stamp,
                )
            )

        if to_write:
            with self._write_lock, self.session() as connection:
                connection.executemany(
                    """
                    INSERT INTO candles (series_id, obs_date, open, high, low, close, volume, source, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (series_id, obs_date) DO UPDATE SET
                        open = excluded.open,
                        high = excluded.high,
                        low = excluded.low,
                        close = excluded.close,
                        volume = excluded.volume,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                    """,
                    to_write,
                )

        if bad:
            self.quarantine_bars(key, bad)

        # 双写归档：抓回来的整段历史都进文件档案（归档自带改写窗口与去重）
        # 只有真实行情源进档案，演示序列与测试数据一律排除
        if is_archivable(source):
            try:
                self.archive.write_bars(key, input_rows, source)
            except Exception:  # noqa: BLE001 - 归档失败不能影响热数据
                pass

        coverage = self.candle_coverage(key)
        return {
            "inserted": inserted,
            "updated": updated,
            "kept": kept,
            "quarantined": len(bad),
            "rows": int(coverage["rows"]),
            "firstDate": coverage["firstDate"],
            "lastDate": coverage["lastDate"],
        }

    def candle_coverage(self, series_id: str) -> dict:
        with self.session() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n, MIN(obs_date) AS first_date, MAX(obs_date) AS last_date "
                "FROM candles WHERE series_id = ?",
                (str(series_id),),
            ).fetchone()
        return {
            "rows": int(row["n"]),
            "firstDate": row["first_date"],
            "lastDate": row["last_date"],
        }

    # ------------------------------------------------------------------ #
    # 异常数据隔离区
    # ------------------------------------------------------------------ #
    def quarantine_bars(
        self,
        series_id: str,
        bad_rows: Iterable[tuple[str, str, str]],
    ) -> int:
        """把不合法的行写进隔离区留档：主表不受影响，但证据不丢。"""
        records = [
            (str(series_id), str(day)[:10], str(payload), str(reason), now_iso())
            for day, reason, payload in bad_rows
        ]
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO bar_quarantine (series_id, obs_date, payload, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                records,
            )
        return len(records)

    def recent_quarantine(self, limit: int = 50) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM bar_quarantine ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ #
    # 序列同步状态：覆盖区间 / 最后成功 / 最后错误 / 退避时间
    # ------------------------------------------------------------------ #
    def series_state(self, series_id: str) -> dict | None:
        with self.session() as connection:
            row = connection.execute(
                "SELECT * FROM series_state WHERE series_id = ?", (str(series_id),)
            ).fetchone()
        return dict(row) if row else None

    def series_states(self) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM series_state ORDER BY series_id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def note_series_success(
        self,
        series_id: str,
        source: str,
        *,
        status: str = "ok",
        note: str | None = None,
    ) -> dict:
        """标记一次成功同步：清零失败计数、记录覆盖区间与最后成功时间。"""
        key = str(series_id)
        coverage = self.candle_coverage(key)
        stamp = now_iso()
        with self._write_lock, self.session() as connection:
            connection.execute(
                """
                INSERT INTO series_state (
                    series_id, source, rows, first_date, last_date,
                    last_success_at, last_attempt_at, last_error, next_retry_at,
                    fail_count, status, note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 0, ?, ?, ?)
                ON CONFLICT (series_id) DO UPDATE SET
                    source = excluded.source,
                    rows = excluded.rows,
                    first_date = excluded.first_date,
                    last_date = excluded.last_date,
                    last_success_at = excluded.last_success_at,
                    last_attempt_at = excluded.last_attempt_at,
                    last_error = NULL,
                    next_retry_at = NULL,
                    fail_count = 0,
                    status = excluded.status,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    str(source),
                    int(coverage["rows"]),
                    coverage["firstDate"],
                    coverage["lastDate"],
                    stamp,
                    stamp,
                    str(status),
                    note,
                    stamp,
                ),
            )
        return self.series_state(key) or {}

    def note_series_failure(
        self,
        series_id: str,
        error: str,
        *,
        source: str | None = None,
        backoff_seconds: int | None = None,
    ) -> dict:
        """标记一次失败同步：失败计数 +1，并按指数退避写入下次可重试时间。"""
        key = str(series_id)
        current = self.series_state(key) or {}
        fail_count = int(current.get("fail_count") or 0) + 1
        # 失败时也要反映「本地还留着多少历史」，不能因为一次抓取失败就显示为空
        coverage = self.candle_coverage(key)
        if backoff_seconds is None:
            # 60s → 120s → 240s … 上限 30 分钟，避免反复撞墙被拒
            backoff_seconds = min(1800, 60 * (2 ** (fail_count - 1)))
        stamp = now_iso()
        retry_at = (datetime.now() + timedelta(seconds=int(backoff_seconds))).replace(
            microsecond=0
        ).isoformat()
        with self._write_lock, self.session() as connection:
            connection.execute(
                """
                INSERT INTO series_state (
                    series_id, source, rows, first_date, last_date,
                    last_success_at, last_attempt_at, last_error, next_retry_at,
                    fail_count, status, note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (series_id) DO UPDATE SET
                    source = COALESCE(excluded.source, series_state.source),
                    last_attempt_at = excluded.last_attempt_at,
                    last_error = excluded.last_error,
                    next_retry_at = excluded.next_retry_at,
                    fail_count = excluded.fail_count,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    source or current.get("source"),
                    int(coverage["rows"]),
                    coverage["firstDate"] or current.get("first_date"),
                    coverage["lastDate"] or current.get("last_date"),
                    current.get("last_success_at"),
                    stamp,
                    str(error)[:500],
                    retry_at,
                    fail_count,
                    "error",
                    current.get("note"),
                    stamp,
                ),
            )
        return self.series_state(key) or {}

    def series_in_backoff(self, series_id: str) -> bool:
        """是否仍处于失败冷却期（冷却期内不再重复请求行情源）。"""
        state = self.series_state(series_id)
        if not state:
            return False
        retry_at = state.get("next_retry_at")
        if not retry_at:
            return False
        return str(retry_at) > now_iso()

    # ------------------------------------------------------------------ #
    # 回测留档：参数 + 结论 + 数据指纹，保证结果可复现
    # ------------------------------------------------------------------ #
    def data_fingerprint(self, series_ids: Iterable[str]) -> dict:
        """对参与回测的本地日线计算指纹（行数 / 覆盖区间 / 校验和）。

        回测只读本地数据（归档档案 + SQLite 热数据），不发任何外部请求；
        指纹用于确认「同一份数据 + 同一组参数 = 同一份结论」。
        """
        ids = sorted({str(item) for item in series_ids})
        digest = hashlib.sha256()
        rows = 0
        first_date: str | None = None
        last_date: str | None = None
        for key in ids:
            for row in self.candles_for_backtest(key):
                rows += 1
                day = str(row["date"])
                if first_date is None or day < first_date:
                    first_date = day
                if last_date is None or day > last_date:
                    last_date = day
                digest.update(
                    "|".join(
                        [
                            key,
                            day,
                            f"{float(row['open']):.4f}",
                            f"{float(row['high']):.4f}",
                            f"{float(row['low']):.4f}",
                            f"{float(row['close']):.4f}",
                            f"{float(row.get('volume') or 0):.0f}",
                        ]
                    ).encode("utf-8")
                )
                digest.update(b"\n")
        return {
            "series": len(ids),
            "rows": rows,
            "firstDate": first_date,
            "lastDate": last_date,
            "checksum": digest.hexdigest()[:16],
        }

    def record_backtest_run(
        self,
        params: dict,
        summary: dict,
        snapshot: dict,
    ) -> int:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "INSERT INTO backtest_runs (created_at, params, summary, snapshot) VALUES (?, ?, ?, ?)",
                (
                    now_iso(),
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                    json.dumps(snapshot, ensure_ascii=False),
                ),
            )
            return int(cursor.lastrowid)

    def recent_backtest_runs(self, limit: int = 20) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM backtest_runs ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        result: list[dict] = []
        for row in rows:
            item = dict(row)
            for key in ("params", "summary", "snapshot"):
                try:
                    item[key] = json.loads(item[key]) if item[key] else {}
                except (TypeError, ValueError):
                    item[key] = {}
            result.append(item)
        return result

    # ------------------------------------------------------------------ #
    # 全 A 快照 / 财务指标 / 选股结果
    # ------------------------------------------------------------------ #
    def replace_stock_snapshot(self, trade_date: str, rows: Iterable[dict]) -> int:
        """写入某个交易日的全 A 快照（选股粗筛的输入）。"""
        stamp = now_iso()
        records: list[tuple] = []
        for row in rows:
            code = str(row.get("code") or "").strip()
            if not code:
                continue
            records.append(
                (
                    str(trade_date)[:10],
                    code,
                    str(row.get("name") or ""),
                    str(row.get("board") or ""),
                    row.get("close"),
                    row.get("changePct"),
                    row.get("amount"),
                    row.get("turnover"),
                    row.get("pe"),
                    row.get("pb"),
                    row.get("floatCap"),
                    row.get("totalCap"),
                    row.get("return60"),
                    row.get("returnYtd"),
                    row.get("roe"),
                    row.get("netProfit"),
                    stamp,
                )
            )
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO stock_daily_snapshot (
                    trade_date, code, name, board, close, change_pct, amount, turnover,
                    pe, pb, float_cap, total_cap, return60, return_ytd, roe, net_profit, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (trade_date, code) DO UPDATE SET
                    name = excluded.name,
                    board = excluded.board,
                    close = excluded.close,
                    change_pct = excluded.change_pct,
                    amount = excluded.amount,
                    turnover = excluded.turnover,
                    pe = excluded.pe,
                    pb = excluded.pb,
                    float_cap = excluded.float_cap,
                    total_cap = excluded.total_cap,
                    return60 = excluded.return60,
                    return_ytd = excluded.return_ytd,
                    roe = excluded.roe,
                    net_profit = excluded.net_profit,
                    updated_at = excluded.updated_at
                """,
                records,
            )
        return len(records)

    def stock_snapshot(self, trade_date: str) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM stock_daily_snapshot WHERE trade_date = ? ORDER BY amount DESC",
                (str(trade_date)[:10],),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_stock_snapshot(self) -> dict | None:
        """最近一个已有全 A 快照的交易日及其内容。"""
        with self.session() as connection:
            row = connection.execute(
                "SELECT trade_date, COUNT(*) n FROM stock_daily_snapshot "
                "GROUP BY trade_date ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
        if not row or int(row["n"]) <= 0:
            return None
        trade_date = str(row["trade_date"])
        return {"date": trade_date, "count": int(row["n"]), "rows": self.stock_snapshot(trade_date)}

    def prune_stock_snapshots(self, keep_days: int = 30) -> int:
        """只保留最近若干个交易日的全 A 快照，避免快照表无限增长。"""
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "DELETE FROM stock_daily_snapshot WHERE trade_date < "
                "(SELECT MIN(trade_date) FROM (SELECT DISTINCT trade_date FROM stock_daily_snapshot "
                "ORDER BY trade_date DESC LIMIT ?))",
                (int(keep_days),),
            )
            return int(cursor.rowcount or 0)

    def stock_snapshot_dates(self, limit: int = 10) -> list[str]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT trade_date, COUNT(*) n FROM stock_daily_snapshot "
                "GROUP BY trade_date ORDER BY trade_date DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [str(row["trade_date"]) for row in rows if int(row["n"]) > 0]

    def upsert_stock_fundamentals(self, code: str, reports: Iterable[dict]) -> int:
        """缓存 F10 主要财务指标（按报告期）。"""
        stamp = now_iso()
        records: list[tuple] = []
        for report in reports:
            report_date = str(report.get("reportDate") or "")[:10]
            if not report_date:
                continue
            records.append(
                (
                    str(code),
                    report_date,
                    str(report.get("reportName") or ""),
                    report.get("roe"),
                    report.get("roic"),
                    report.get("cashflowPerShare"),
                    report.get("netCashOperate"),
                    report.get("netProfit"),
                    report.get("revenue"),
                    report.get("grossMargin"),
                    report.get("debtRatio"),
                    "eastmoney_f10",
                    stamp,
                )
            )
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO stock_fundamentals (
                    code, report_date, report_name, roe, roic, cashflow_per_share,
                    net_cash_operate, net_profit, revenue, gross_margin, debt_ratio,
                    source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (code, report_date) DO UPDATE SET
                    report_name = excluded.report_name,
                    roe = excluded.roe,
                    roic = excluded.roic,
                    cashflow_per_share = excluded.cashflow_per_share,
                    net_cash_operate = excluded.net_cash_operate,
                    net_profit = excluded.net_profit,
                    revenue = excluded.revenue,
                    gross_margin = excluded.gross_margin,
                    debt_ratio = excluded.debt_ratio,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                records,
            )
        return len(records)

    def stock_fundamentals(self, code: str) -> list[dict]:
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM stock_fundamentals WHERE code = ? ORDER BY report_date DESC",
                (str(code),),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_screener_run(
        self, kind: str, params: dict, as_of: str | None = None
    ) -> int:
        with self._write_lock, self.session() as connection:
            cursor = connection.execute(
                "INSERT INTO screener_runs (created_at, kind, status, as_of, params) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    now_iso(),
                    str(kind),
                    "running",
                    as_of,
                    json.dumps(params, ensure_ascii=False, default=str),
                ),
            )
            return int(cursor.lastrowid)

    def finish_screener_run(
        self, run_id: int, status: str, summary: dict, message: str
    ) -> None:
        with self._write_lock, self.session() as connection:
            connection.execute(
                "UPDATE screener_runs SET status = ?, summary = ?, message = ? WHERE id = ?",
                (
                    str(status),
                    json.dumps(summary, ensure_ascii=False, default=str),
                    str(message)[:500],
                    int(run_id),
                ),
            )

    def save_screener_results(self, run_id: int, kind: str, rows: Iterable[dict]) -> int:
        stamp = now_iso()
        records: list[tuple] = []
        for row in rows:
            records.append(
                (
                    int(run_id),
                    str(kind),
                    str(row.get("code")),
                    str(row.get("name") or ""),
                    str(row.get("market") or ""),
                    str(row.get("board") or ""),
                    row.get("close"),
                    row.get("changePct"),
                    row.get("amount"),
                    row.get("turnover"),
                    row.get("floatCap"),
                    row.get("return60"),
                    row.get("roe"),
                    row.get("roic"),
                    row.get("cashflowPeriods"),
                    row.get("base"),
                    row.get("trend"),
                    row.get("j"),
                    row.get("distancePct"),
                    row.get("score"),
                    json.dumps(row.get("tags") or [], ensure_ascii=False),
                    str(row.get("reason") or "")[:300],
                    stamp,
                )
            )
        if not records:
            return 0
        with self._write_lock, self.session() as connection:
            connection.executemany(
                """
                INSERT INTO screener_results (
                    run_id, kind, code, name, market, board, close, change_pct, amount,
                    turnover, float_cap, return60, roe, roic, cashflow_periods, base,
                    trend, j, distance_pct, score, tags, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )
        return len(records)

    def latest_screener_run(self, kind: str | None = None) -> dict | None:
        with self.session() as connection:
            if kind:
                row = connection.execute(
                    "SELECT * FROM screener_runs WHERE kind = ? ORDER BY id DESC LIMIT 1",
                    (str(kind),),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM screener_runs ORDER BY id DESC LIMIT 1"
                ).fetchone()
        if not row:
            return None
        item = dict(row)
        for key in ("params", "summary"):
            try:
                item[key] = json.loads(item[key]) if item.get(key) else {}
            except (TypeError, ValueError):
                item[key] = {}
        return item

    def latest_screener_results(self, kind: str, limit: int = 60) -> list[dict]:
        run = self.latest_screener_run(kind)
        if not run:
            return []
        with self.session() as connection:
            rows = connection.execute(
                "SELECT * FROM screener_results WHERE run_id = ? AND kind = ? "
                "ORDER BY score DESC, id ASC LIMIT ?",
                (int(run["id"]), str(kind), int(limit)),
            ).fetchall()
        results: list[dict] = []
        for row in rows:
            item = dict(row)
            try:
                item["tags"] = json.loads(item["tags"]) if item.get("tags") else []
            except (TypeError, ValueError):
                item["tags"] = []
            results.append(item)
        return results

    def screener_status(self) -> list[dict]:
        with self.session() as connection:
            groups = connection.execute(
                "SELECT kind, COUNT(*) n, MAX(id) last_id FROM screener_runs GROUP BY kind"
            ).fetchall()
            output: list[dict] = []
            for group in groups:
                kind = str(group["kind"])
                run = connection.execute(
                    "SELECT * FROM screener_runs WHERE id = ?", (int(group["last_id"]),)
                ).fetchone()
                item = dict(run) if run else {}
                for key in ("params", "summary"):
                    try:
                        item[key] = json.loads(item[key]) if item.get(key) else {}
                    except (TypeError, ValueError):
                        item[key] = {}
                count = connection.execute(
                    "SELECT COUNT(*) c FROM screener_results WHERE run_id = ?",
                    (int(group["last_id"]),),
                ).fetchone()
                output.append(
                    {
                        "kind": kind,
                        "runs": int(group["n"]),
                        "results": int(count["c"]) if count else 0,
                        "lastRun": item,
                    }
                )
        return output


db = Database()
