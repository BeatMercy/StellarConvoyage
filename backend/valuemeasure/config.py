"""全局配置：路径、服务参数、数据源、水位分级、MWI 权重与参考模型。

所有可调参数均支持环境变量覆盖，便于不同部署环境调整。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "StellarConvoyage"
APP_TITLE = "利率预期 × 估值水位映射跟踪系统"
APP_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    """读取仓库根目录 .env（不覆盖已存在的环境变量）。"""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

DATA_DIR = Path(os.environ.get("VMS_DATA_DIR", str(BASE_DIR / "backend" / "data")))
DB_PATH = Path(os.environ.get("VMS_DB_PATH", str(DATA_DIR / "valuemeasure.db")))
FRONTEND_DIST = Path(os.environ.get("VMS_FRONTEND_DIST", str(BASE_DIR / "frontend" / "dist")))

# 仓库文档目录：对外以 /docs/<相对路径> 提供静态资源（复盘截图等）
DOCS_DIR = Path(os.environ.get("VMS_DOCS_DIR", str(BASE_DIR / "docs")))
# 交易经验总结（案例清单 + 通达信截图）
TRADE_CONCLUDE_DIR = Path(
    os.environ.get("VMS_TRADE_CONCLUDE_DIR", str(DOCS_DIR / "TradeConclude"))
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y"}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(float(os.environ.get(name, "") or default))
    except ValueError:
        return default


# --------------------------------------------------------------------------- #
# 服务参数
# --------------------------------------------------------------------------- #
HOST = os.environ.get("VMS_HOST", "0.0.0.0")
PORT = _env_int("VMS_PORT", 6880)
AUTO_SYNC = _env_bool("VMS_AUTO_SYNC", True)
SYNC_START_DATE = os.environ.get("VMS_SYNC_START", "2018-01-01")
FRED_TIMEOUT = _env_float("VMS_FRED_TIMEOUT", 8.0)
HTTP_TIMEOUT = _env_float("VMS_HTTP_TIMEOUT", 25.0)
USER_AGENT = "StellarConvoyage/1.0 (+local macro valuation dashboard)"

# K 线长期归档：与 SQLite 并列的独立档案库（按标的 + 年份落 CSV）
KLINE_ARCHIVE_ENABLED = _env_bool("VMS_KLINE_ARCHIVE", True)
KLINE_ARCHIVE_DIR = Path(os.environ.get("VMS_KLINE_DIR", str(DATA_DIR / "klines")))
# 归档改写窗口：同一日期只有落在最近 N 根内才允许被刷新，更早历史保持首次落库值
KLINE_ARCHIVE_REVISION_WINDOW = max(0, _env_int("VMS_KLINE_ARCHIVE_REVISION", 120))

# 演示种子数据锚点年份：DB 为空时自动生成，保证离线可用
SEED_ENABLED = _env_bool("VMS_SEED", True)
SEED_START_DATE = os.environ.get("VMS_SEED_START", "2018-01-01")

# 首个真实同步落库后，是否自动删除同序列的演示数据
PURGE_SEED_ON_SYNC = _env_bool("VMS_PURGE_SEED", True)

# --------------------------------------------------------------------------- #
# 数据序列定义
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SeriesDef:
    id: str
    name: str
    short_name: str
    unit: str
    category: str  # rate | spread | fundamental
    description: str
    fred: str | None = None
    treasury: str | None = None
    nyfed: str | None = None
    derived: bool = False
    demo_only: bool = False
    decimals: int = 2


SERIES: tuple[SeriesDef, ...] = (
    SeriesDef(
        id="DGS10",
        name="10 年期美债收益率",
        short_name="10Y",
        unit="%",
        category="rate",
        description="美国 10 年期国债到期收益率，全球风险资产折现率的定价锚。",
        fred="DGS10",
        treasury="10 Yr",
    ),
    SeriesDef(
        id="DGS30",
        name="30 年期美债收益率",
        short_name="30Y",
        unit="%",
        category="rate",
        description="美国 30 年期国债到期收益率，反映长期通胀与期限溢价。",
        fred="DGS30",
        treasury="30 Yr",
    ),
    SeriesDef(
        id="DGS2",
        name="2 年期美债收益率",
        short_name="2Y",
        unit="%",
        category="rate",
        description="美国 2 年期国债收益率，对美联储政策路径最敏感。",
        fred="DGS2",
        treasury="2 Yr",
    ),
    SeriesDef(
        id="EFFR",
        name="联邦基金有效利率",
        short_name="EFFR",
        unit="%",
        category="rate",
        description="美联储隔夜拆借有效利率（Effective Federal Funds Rate）。",
        fred="DFF",
        nyfed="EFFR",
    ),
    SeriesDef(
        id="T10Y2Y",
        name="期限利差 (10Y − 2Y)",
        short_name="10Y-2Y",
        unit="%",
        category="spread",
        description="收益率曲线陡峭度，倒挂通常预示紧缩与衰退压力。",
        derived=True,
    ),
    SeriesDef(
        id="HYOAS",
        name="高收益债利差 (OAS)",
        short_name="HY OAS",
        unit="%",
        category="spread",
        description="ICE BofA 高收益债期权调整利差，用于修正分母中的信用风险溢价。",
        fred="BAMLH0A0HYM2",
    ),
    SeriesDef(
        id="EPS_REVISION",
        name="盈利修正动量（演示代理）",
        short_name="EPS Rev.",
        unit="pct",
        category="fundamental",
        description="市场一致预期 EPS 修正广度代理指标，仅用于演示，不构成投资建议。",
        demo_only=True,
    ),
    SeriesDef(
        id="AMV",
        name="指南针 0AMV 活跃市值",
        short_name="0AMV",
        unit="点",
        category="sentiment",
        description="指南针活跃市值指数（0AMV / 活筹指数），由日 K 截图数字化得到，反映活跃筹码与资金数量。",
    ),
    SeriesDef(
        id="AMV_MODEL",
        name="0AMV 全 A 重建",
        short_name="0AMV 全A",
        unit="点",
        category="sentiment",
        description="用东财全 A 股日线与历史股本，按活跃筹码池公式重建的 0AMV；覆盖 2010 年至今，非指南针官方数据。",
    ),
)

SERIES_BY_ID: dict[str, SeriesDef] = {s.id: s for s in SERIES}
CORE_SERIES: tuple[str, ...] = ("DGS10", "DGS30", "DGS2", "EFFR")
SYNCABLE_SERIES: tuple[str, ...] = ("DGS10", "DGS30", "DGS2", "EFFR", "HYOAS", "AMV")

SOURCE_LABELS: dict[str, str] = {
    "fred": "FRED · 圣路易斯联储",
    "treasury": "美国财政部",
    "nyfed": "纽约联储",
    "seed": "离线演示数据",
    "derived": "派生计算",
    "compass_screenshot": "指南针截图数字化",
    "eastmoney_all_a": "东财全A重建",
    "eastmoney_sync": "东财全A同步",
    "tencent_sync": "腾讯全A同步",
    "manual_snapshot": "指南针实际快照",
    "none": "未接入",
}

SERIES_COLORS: dict[str, str] = {
    "DGS10": "#fafdfc",
    "DGS30": "#d5c9e3",
    "DGS2": "#bcd9ec",
    "EFFR": "#eed49e",
    "HYOAS": "#f5b7ae",
    "T10Y2Y": "#b0e2d4",
    "EPS_REVISION": "#e6bfd4",
    "AMV": "#eed49e",
    "AMV_MODEL": "#b0e2d4",
}

DATA_MODE_LABELS: dict[str, str] = {
    "live": "实时数据",
    "mixed": "部分实时",
    "demo": "离线演示",
}

# --------------------------------------------------------------------------- #
# 水位分级（对应《利率估值理论》四大象限）
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Zone:
    id: str
    level: int
    name: str
    short_name: str
    lower: float | None
    upper: float | None
    range_label: str
    band_label: str
    color: str
    tone: str
    description: str
    strategy: str


ZONES: tuple[Zone, ...] = (
    Zone(
        id="zone1",
        level=1,
        name="极度宽松区",
        short_name="水位一",
        lower=None,
        upper=0.015,
        range_label="< 1.5%",
        band_label="-15% ~ -20%",
        color="#b6e5e7",
        tone="loose",
        description="分母极低，资产估值对流动性的风吹草动极度敏感，泡沫极易滋生。",
        strategy="严控高久期资产风险，监测流动性边际收紧信号。",
    ),
    Zone(
        id="zone2",
        level=2,
        name="偏低 / 宽松区",
        short_name="水位二",
        lower=0.015,
        upper=0.030,
        range_label="1.5% ~ 3.0%",
        band_label="-7% ~ -11%",
        color="#c8e3be",
        tone="easy",
        description="估值扩张区间，市场偏好成长型、长久期资产，分母弹性仍然显著。",
        strategy="顺势做多，但需警惕通胀抬头带来的利率跳升。",
    ),
    Zone(
        id="zone3",
        level=3,
        name="中性 / 均衡区",
        short_name="水位三",
        lower=0.030,
        upper=0.045,
        range_label="3.0% ~ 4.5%",
        band_label="-5% ~ -7%",
        color="#eed49e",
        tone="neutral",
        description="宏观平衡态，分母效应减弱，市场回归基本面（分子）驱动。",
        strategy="均衡配置，关注现金流与业绩的超预期表现。",
    ),
    Zone(
        id="zone4",
        level=4,
        name="高位 / 紧缩区",
        short_name="水位四",
        lower=0.045,
        upper=None,
        range_label="> 4.5%",
        band_label="< -5%",
        color="#f5b7ae",
        tone="tight",
        description="「杀估值」进入尾声或钝化期，边际利率变动对估值的冲击显著减弱。",
        strategy="重心转向分子挖掘，寻找现金流坚挺、抗通胀的标的。",
    ),
)

ZONE_THRESHOLDS = (0.015, 0.030, 0.045)  # 可在需求变更时集中调整

# --------------------------------------------------------------------------- #
# 综合宏观水位指数 MWI
# --------------------------------------------------------------------------- #
MWI_WEIGHTS = {
    "rate": _env_float("VMS_MWI_W_RATE", 0.55),
    "growth": _env_float("VMS_MWI_W_GROWTH", 0.25),
    "risk": _env_float("VMS_MWI_W_RISK", 0.20),
}
MWI_NORMALIZERS = {
    "rate_max": 0.08,       # 8% 视作利率压力上限
    "growth_max": 0.15,     # 15% 视作盈利增长上限
    "risk_max": 0.10,       # 10% HY OAS 视作风险溢价上限
}
MWI_LEVELS = (
    (20.0, "极低水位 / 全面宽松", "loose"),
    (40.0, "偏低水位 / 宽松", "easy"),
    (60.0, "中性水位 / 均衡", "neutral"),
    (80.0, "偏高水位 / 偏紧", "tight"),
    (100.01, "高压水位 / 紧缩", "stress"),
)

# --------------------------------------------------------------------------- #
# 参考估值模型（估值大盘使用的基准公司假设）
# --------------------------------------------------------------------------- #
REFERENCE_MODEL = {
    "cashFlow": 100.0,
    "horizon": 10,
    "nearTermGrowth": 0.08,
    "highGrowthYears": 5,
    "terminalGrowth": 0.03,
    "riskPremium": 0.035,
}

# 25bp 冲击阶梯（bp）
SHOCK_LADDER = (-100, -75, -50, -25, 0, 25, 50, 75, 100)

# 默认风险溢价假设：HY OAS 缺失时的替代值（%）
DEFAULT_RISK_PREMIUM = _env_float("VMS_RISK_PREMIUM", 0.040)
DEFAULT_EPS_GROWTH = _env_float("VMS_EPS_GROWTH", 0.08)

# 联动矩阵判定阈值
RATE_MOVE_THRESHOLD_BP = 5.0
EARNINGS_MOVE_THRESHOLD = 0.20

# --------------------------------------------------------------------------- #
# 长期跟踪（个股买卖计划）
# --------------------------------------------------------------------------- #
# 与通达信主图指标 V2 的参数一一对应
TRACK_SERIES_PREFIX = "STK:"
TRACK_MA_PERIODS = (10, 20, 60, 120)  # 长期趋势四条均线（对应公式参数 M1~M4）
TRACK_S1_THRESHOLD = 7               # S1 打分门槛（8 严格 / 7 标准 / 6 灵敏）
TRACK_S2_MAX_GAP = 25                # 两次 S1 的最大间隔（交易日）
TRACK_BUY_WINDOW = 30                # 买点后多少日内允许触发减仓
TRACK_KLINE_LIMIT = 520              # 每只标的保留的日线根数
# 跟踪清单刷新：并发抓取线程数 + 单源超时（一只标的慢不拖垮整批）
TRACK_REFRESH_WORKERS = max(1, _env_int("VMS_TRACK_REFRESH_WORKERS", 8))
TRACK_FETCH_TIMEOUT = _env_float("VMS_TRACK_FETCH_TIMEOUT", 5.0)


# --------------------------------------------------------------------------- #
# 选股（全市场筛选）
# --------------------------------------------------------------------------- #

# 候选池范围：沪深主板 + 创业板 + 科创板（不含北交所）
SCREENER_BOARDS = ("沪主板", "深主板", "创业板", "科创板")
# 候选池规模：按当日成交额降序取前 N 只，保证流动性与信号质量
SCREENER_CANDIDATE_LIMIT = max(10, _env_int("VMS_SCREENER_CANDIDATES", 100))
# 候选股单日成交额门槛（元）：低于该值不进候选池
SCREENER_MIN_AMOUNT = _env_float("VMS_SCREENER_MIN_AMOUNT", 3.0e8)
# 抓取候选股日线的根数：长期趋势用到 MA120，需要留足余量
SCREENER_KLINE_LIMIT = max(150, min(520, _env_int("VMS_SCREENER_KLINE_LIMIT", 300)))
# 右侧信号：短期趋势与长期趋势的接近带宽（1% = 0.01）
SCREENER_RIGHT_BAND = _env_float("VMS_SCREENER_RIGHT_BAND", 0.01)
# 右侧信号：金叉后仍算「右侧」的交易日窗口
SCREENER_CROSS_WINDOW = max(3, min(120, _env_int("VMS_SCREENER_CROSS_WINDOW", 30)))
# 右侧选股是否要求市场整体走强（流通市值加权全市场涨跌幅 > 0）
SCREENER_REQUIRE_UP_MARKET = _env_bool("VMS_SCREENER_REQUIRE_UP_MARKET", True)
# 买点选股：买点信号的回看窗口（交易日）
SCREENER_BUY_LOOKBACK = max(3, min(60, _env_int("VMS_SCREENER_BUY_LOOKBACK", 10)))
# ROI 选股门槛：ROE 下限（%）、ROIC 下限（%）、经营现金流需连续为正的报告期数
SCREENER_ROE_MIN = _env_float("VMS_SCREENER_ROE_MIN", 10.0)
SCREENER_ROIC_MIN = _env_float("VMS_SCREENER_ROIC_MIN", 0.0)
SCREENER_CASHFLOW_PERIODS = max(1, min(6, _env_int("VMS_SCREENER_CASHFLOW_PERIODS", 3)))
# 每日 0AMV 同步完成后是否自动跑一遍右侧选股
SCREENER_AUTO_RIGHT_SIDE = _env_bool("VMS_SCREENER_AUTO", True)
# 选股阶段的并发抓取线程数（行情源对高频请求会限流，默认压到 4）
SCREENER_WORKERS = max(1, min(16, _env_int("VMS_SCREENER_WORKERS", 4)))
# 每个请求发起前的间隔（秒）：错开并发，避免被行情源限流
SCREENER_REQUEST_PAUSE = _env_float("VMS_SCREENER_REQUEST_PAUSE", 0.12)
# 单只日线的抓取超时（秒）：行情源不可用时要快速失败，不拖住整轮选股
SCREENER_FETCH_TIMEOUT = _env_float("VMS_SCREENER_FETCH_TIMEOUT", 6.0)
# 连续失败多少只就判定行情源整体不可用，放弃本轮剩余抓取（走本地缓存）
SCREENER_FAIL_THRESHOLD = max(3, _env_int("VMS_SCREENER_FAIL_THRESHOLD", 8))

# ---------------------------------------------------------------------------
# DCBP 底部反转选股：成分股范围、是否要求底背离、每日自动执行时间
# ---------------------------------------------------------------------------
# 候选池取中证500 + 中证1000 成分股（新浪指数最新成份页），不做成交额截断
SCREENER_DCBP_INDICES = ("000905", "000852")
SCREENER_DCBP_INDEX_LABELS = {"000905": "中证500", "000852": "中证1000"}
# 各指数的成分数量：只用于「抓到的名单是否完整」的告警，不参与筛选
SCREENER_DCBP_INDEX_SIZES = {"000905": 500, "000852": 1000}
# 是否要求底背离：True = 0 轴下方拐头 + 底背离（与页面默认一致），False = 只看 0 轴下方拐头
SCREENER_DCBP_REQUIRE_DIV = _env_bool("VMS_SCREENER_DCBP_DIV", True)
# 成分股名单缓存时长（小时）：成分调整频率低，默认缓存一周
SCREENER_DCBP_CONS_TTL_HOURS = max(1, _env_int("VMS_SCREENER_DCBP_CONS_TTL", 168))


# --------------------------------------------------------------------------- #
# 运行时
# --------------------------------------------------------------------------- #
def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
