"""长期跟踪策略回测：按「指标信号 + 买卖计划」逐根日线重放，统计收益效果。

回测口径（页签里会原样展示，避免误读）：
  * 信号来源：engine.indicator 的逐柱信号（buy / probe / add / reduce / s1 / s2），
    与长期跟踪页显示的信号是同一套计算，逐柱因果，不含未来函数；
  * 计划价：使用当前跟踪清单里填写的买入区间、加仓价、目标价、止损价，
    整套计划贯穿回测全程（计划本身是事后维护的，这一点是回测的固有偏差）；
  * 成交：默认信号当日收盘价成交，也可切换为次日开盘价成交；
  * 成本：买卖各扣一次费用（默认万分之五，可调）；
  * 仓位：每只标的独立账户、按目标仓位百分比建仓，互不占用资金，
    组合层面用等权净值汇总。

数据来源：只读本地 SQLite 的 candles 表，回测过程不发任何外部请求，
不存在被行情源拒绝访问的风险。运行结束会把「参数 + 结论 + 数据指纹」写入
backtest_runs 表留档，保证同一份数据 + 同一组参数能复现同一份结论。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..data import klines
from ..engine import indicator
from ..services import track
from ..utils.errors import ValidationError

TRADING_DAYS_PER_YEAR = 244

EXEC_MODES = {"close": "信号当日收盘价", "next_open": "次日开盘价"}

ACTION_LABELS = {
    "clear": "清仓",
    "reduce": "减仓",
    "buy": "买点分批买入",
    "probe": "临界试探",
    "add": "深跌加仓",
    "zone": "买入区间建仓",
    "hold": "等待",
}


# 信号处理逻辑的默认比例（与回测实现初期完全等价）
#
# 比例带符号：
#   正值 = 加仓（按「补足目标仓位」的缺口买入）
#   负值 = 减仓（按当前持仓卖出）
#   0   = 该信号不操作
#
#   s1     S1 高位放量大阴线 → -100% = 清仓
#   b1     B1 J<0 超跌买点   → +50%  = 买一半缺口
#   add    超B 加仓          → +100% = 补满到目标仓位
#   reduce 减仓信号          → -50%  = 卖一半持仓
DEFAULT_SIGNAL_RATIOS: dict[str, float] = {
    "s1": -1.0,
    "b1": 0.5,
    "add": 1.0,
    "reduce": -0.5,
}

SIGNAL_RATIO_LABELS: dict[str, str] = {
    "s1": "S1",
    "b1": "B1",
    "add": "超B",
    "reduce": "减仓",
}


@dataclass(frozen=True)
class BacktestParams:
    initial_capital: float = 100_000.0
    position_pct: float = 20.0
    execution: str = "close"
    cost_bps: float = 5.0
    use_zone_entry: bool = False
    min_bars: int = 60
    start_date: str | None = None
    end_date: str | None = None
    trend_filter: bool = True
    # 信号处理逻辑比例（百分数，带符号：正=加仓、负=减仓、0=不操作）
    s1_pct: float = DEFAULT_SIGNAL_RATIOS["s1"] * 100
    b1_pct: float = DEFAULT_SIGNAL_RATIOS["b1"] * 100
    add_pct: float = DEFAULT_SIGNAL_RATIOS["add"] * 100
    reduce_pct: float = DEFAULT_SIGNAL_RATIOS["reduce"] * 100
    # 按趋势线安排策略：短期趋势线穿越长期趋势线时的加减仓
    use_trend_cross: bool = True
    cross_down_pct: float = -20.0
    cross_up_pct: float = 20.0
    # 穿越基准：base = 短期趋势线 EMA(EMA(C,10),10)；close = 收盘价
    cross_basis: str = "base"

    def signal_ratios(self) -> dict[str, float]:
        """转成带符号的比例字典（-1 ~ 1），供 decide() 使用。"""
        return {
            "s1": self._signed(self.s1_pct),
            "b1": self._signed(self.b1_pct),
            "add": self._signed(self.add_pct),
            "reduce": self._signed(self.reduce_pct),
        }

    @staticmethod
    def _signed(value: float) -> float:
        """限制到 -100% ~ 100%，并保留符号。"""
        return max(-1.0, min(1.0, float(value or 0.0) / 100.0))


# --------------------------------------------------------------------------- #
# 策略决策：与长期跟踪页的建议同源同序
# --------------------------------------------------------------------------- #
def _signed_decision(ratio: float, label: str) -> dict:
    """按带符号比例生成一条决策。

    正值 = 加仓（按「补足目标仓位」的缺口买入）；负值 = 减仓（按当前持仓卖出）；
    0 = 该信号不操作。卖出的绝对值 100% 视为清仓，否则是减仓。
    """
    value = float(ratio or 0.0)
    if value > 0:
        return {
            "action": "buy",
            "ratio": value,
            "label": f"{label}（加仓 {round(value * 100)}%）",
        }
    if value < 0:
        magnitude = abs(value)
        return {
            "action": "clear" if magnitude >= 0.999 else "reduce",
            "ratio": magnitude,
            "label": f"{label}（减仓 {round(magnitude * 100)}%）",
        }
    return {"action": "hold", "ratio": 0.0, "label": f"{label}（不操作）"}


def decide(item: dict, bar: dict, ratios: dict[str, float] | None = None) -> dict:
    """把「指标信号 + 买卖计划」合成一条结构化决策。

    判定顺序与 track._advice 完全一致：先看指标信号，再看计划价位。

    ratios 是信号处理逻辑比例（S1 卖出 / B1 买入 / 超B 买入 / 减仓卖出），
    不传时用 DEFAULT_SIGNAL_RATIOS —— 与长期跟踪页的建议保持 0 差异。
    """
    flags = bar.get("flags") or {}
    price = float(bar.get("close") or 0.0)
    conf = {**DEFAULT_SIGNAL_RATIOS, **(ratios or {})}

    if flags.get("s2"):
        return {"action": "clear", "ratio": 1.0, "label": "S2 二次派发"}
    if flags.get("s1"):
        return _signed_decision(conf["s1"], "S1 高位放量大阴线")
    if flags.get("reduce"):
        return _signed_decision(conf["reduce"], "减仓信号")
    if flags.get("buy"):
        return _signed_decision(conf["b1"], "J<0 超跌买点")
    if flags.get("probe"):
        return {"action": "probe", "ratio": 0.25, "label": "临界买点"}
    if flags.get("add"):
        return _signed_decision(conf["add"], "超B 加仓")

    stop = item.get("stop_price")
    target1 = item.get("target1")
    target2 = item.get("target2")
    buy_low = item.get("buy_low")
    buy_high = item.get("buy_high")

    if stop and price <= float(stop):
        return {"action": "clear", "ratio": 1.0, "label": "触及止损"}
    if target2 and price >= float(target2):
        return {"action": "clear", "ratio": 1.0, "label": "到达第二目标"}
    if target1 and price >= float(target1):
        return {"action": "reduce", "ratio": 1 / 3, "label": "到达第一目标"}
    if buy_low and buy_high and float(buy_low) <= price <= float(buy_high):
        return {"action": "zone", "ratio": 0.5, "label": "进入计划买入区"}
    return {"action": "hold", "ratio": 0.0, "label": "等待"}


# --------------------------------------------------------------------------- #
# 买入趋势过滤
# --------------------------------------------------------------------------- #
BUY_ACTIONS = {"buy", "probe", "add", "zone"}


def _trend_allows_buy(bar: dict, prev_bar: dict | None = None) -> bool:
    """短期趋势价 > 长期趋势价 时才允许买入。

    短期趋势价 = base = EMA(EMA(C,10),10)（公式里的「短期底部」）
    长期趋势价 = trend = (MA10+MA20+MA60+MA120)/4（公式里的「长期趋势」）

    这是多头排列的最低门槛：短期趋势在长期趋势之上，说明中期趋势仍向上，
    此时左侧超跌买点才是「顺势回调」而不是「下跌趋势里的接飞刀」。

    任一条线缺失（历史不够长）时一律不放行 —— 宁可少买，不猜方向。

    prev_bar 供扩展口径使用（默认不参与判断）。
    """
    base = bar.get("base")
    trend = bar.get("trend")
    if base is None or trend is None:
        return False
    try:
        return float(base) > float(trend)
    except (TypeError, ValueError):
        return False


# --------------------------------------------------------------------------- #
# 按趋势线安排策略：短期趋势线穿越长期趋势线
# --------------------------------------------------------------------------- #
def _cross_value(bar: dict, basis: str) -> float | None:
    """取穿越判定用的数值。

    basis="base"  → 短期趋势线 EMA(EMA(C,10),10)
    basis="close" → 收盘价
    """
    if basis == "close":
        value = bar.get("close")
    else:
        value = bar.get("base")
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _detect_trend_cross(
    bar: dict,
    prev_bar: dict | None,
    basis: str,
) -> str | None:
    """判断本根是否发生趋势线穿越：'up' 上穿 / 'down' 下穿 / None。"""
    if prev_bar is None:
        return None
    current = _cross_value(bar, basis)
    previous = _cross_value(prev_bar, basis)
    trend_now = bar.get("trend")
    trend_prev = prev_bar.get("trend")
    if current is None or previous is None or trend_now is None or trend_prev is None:
        return None
    try:
        current = float(current)
        previous = float(previous)
        trend_now = float(trend_now)
        trend_prev = float(trend_prev)
    except (TypeError, ValueError):
        return None
    # 趋势线本身在移动：用「相对趋势线的偏离」判穿越，避免趋势线抬升造成的假穿越
    above_now = current > trend_now
    above_prev = previous > trend_prev
    if above_now and not above_prev:
        return "up"
    if not above_now and above_prev:
        return "down"
    return None


# --------------------------------------------------------------------------- #
# 单只标的模拟
# --------------------------------------------------------------------------- #
def _simulate(
    item: dict,
    bars: list[dict],
    params: BacktestParams,
) -> dict:
    """bars 必须是 engine.indicator.analyze 输出的逐柱数据（含 flags / scores）。"""
    plan_pct = float(item.get("plan_position") or params.position_pct)
    plan_pct = max(1.0, min(100.0, plan_pct))
    cost_rate = max(0.0, params.cost_bps) / 10000.0
    signal_ratios = params.signal_ratios()

    cash = params.initial_capital
    shares = 0.0
    avg_cost = 0.0
    equity_curve: list[dict] = []
    events: list[dict] = []
    trades: list[dict] = []
    open_trade: dict | None = None
    pending: dict | None = None
    realized_total = 0.0
    bars_in_market = 0
    blocked_buys = 0
    cross_buys = 0
    cross_sells = 0

    def mark_price(index: int) -> float:
        if params.execution == "next_open" and index + 1 < len(bars):
            return float(bars[index + 1]["open"] or bars[index + 1]["close"])
        return float(bars[index]["close"])

    def do_buy(index: int, price: float, amount: float, reason: str) -> None:
        nonlocal cash, shares, avg_cost, open_trade
        amount = max(0.0, min(amount, cash))
        if amount <= 0:
            return
        fee = amount * cost_rate
        quantity = (amount - fee) / price if price > 0 else 0.0
        if quantity <= 0:
            return
        cash -= amount
        shares += quantity
        avg_cost = (avg_cost * (shares - quantity) + price * quantity) / shares if shares else price
        events.append(
            {
                "date": bars[index]["date"],
                "side": "buy",
                "price": round(price, 3),
                "shares": round(quantity, 0),
                "amount": round(amount, 2),
                "reason": reason,
            }
        )
        if open_trade is None:
            open_trade = {
                "entryDate": bars[index]["date"],
                "entryPrice": round(price, 3),
                "shares": round(quantity, 0),
                "exitShares": 0.0,
                "cost": round(amount, 2),
                "pnl": 0.0,
            }

    def do_sell(index: int, price: float, ratio: float, reason: str) -> None:
        nonlocal cash, shares, realized_total, open_trade
        if shares <= 0:
            return
        quantity = shares * max(0.0, min(1.0, ratio))
        if quantity <= 0:
            return
        gross = quantity * price
        fee = gross * cost_rate
        cash += gross - fee
        pnl = (price - avg_cost) * quantity - fee
        realized_total += pnl
        shares -= quantity
        events.append(
            {
                "date": bars[index]["date"],
                "side": "sell",
                "price": round(price, 3),
                "shares": round(quantity, 0),
                "amount": round(gross, 2),
                "pnl": round(pnl, 2),
                "reason": reason,
            }
        )
        if open_trade is not None:
            open_trade["pnl"] = round(open_trade.get("pnl", 0.0) + pnl, 2)
            open_trade["exitShares"] = round(open_trade.get("exitShares", 0.0) + quantity, 0)
        if shares <= 1e-9:
            shares = 0.0
            if open_trade is not None:
                entry = open_trade["entryPrice"]
                open_trade.update(
                    {
                        "exitDate": bars[index]["date"],
                        "exitPrice": round(price, 3),
                        "returnPct": round((price / entry - 1) * 100, 2) if entry else None,
                        "holdDays": _hold_days(bars, open_trade["entryDate"], bars[index]["date"]),
                    }
                )
                trades.append(open_trade)
                open_trade = None

    for index, bar in enumerate(bars):
        # 1) 执行上一根留下的挂单（次日开盘价成交模式）
        if pending is not None:
            action = pending
            pending = None
            price = mark_price(index)
            if action["action"] in {"buy", "probe", "add", "zone"}:
                equity_now = cash + shares * price
                target_value = equity_now * plan_pct / 100.0
                current_value = shares * price
                gap = max(0.0, target_value - current_value)
                # 注意：比例可能是 0（用户配成不操作），不能用 or 兜底
                ratio = float(action["ratio"]) if action.get("ratio") is not None else 0.5
                if action["action"] == "add":
                    # 超B 加仓：按配置比例补足到目标仓位（100% 即补满）
                    amount = gap * ratio
                elif action["action"] == "probe":
                    amount = max(0.0, target_value * 0.25 - current_value)
                else:
                    amount = gap * ratio
                if amount > 0:
                    do_buy(index, price, amount, action["label"])
            else:
                do_sell(
                    index,
                    price,
                    float(action["ratio"]) if action.get("ratio") is not None else 0.0,
                    action["label"],
                )

        # 2) 本根的决策
        decision = decide(item, bar, signal_ratios)
        price_now = float(bar["close"])
        # 买入趋势过滤：短期趋势价未站上长期趋势价时，放棄本次买入
        # （只拦买入，卖出信号照常执行 —— 否则会在下跌趋势里继续满仓扛单）
        if (
            params.trend_filter
            and decision["action"] in BUY_ACTIONS
            and not _trend_allows_buy(bar, bars[index - 1] if index > 0 else None)
        ):
            blocked_buys += 1
            decision = {
                "action": "hold",
                "ratio": 0.0,
                "label": "趋势过滤（短期趋势未站上长期趋势）",
            }
        if decision["action"] == "hold":
            pass
        elif decision["action"] in {"clear", "reduce"}:
            if shares > 0:
                if params.execution == "next_open":
                    pending = decision
                else:
                    do_sell(
                        index,
                        price_now,
                        float(decision["ratio"]) if decision.get("ratio") is not None else 0.0,
                        decision["label"],
                    )
        elif decision["action"] in {"buy", "probe", "add"}:
            if params.execution == "next_open":
                pending = decision
            else:
                equity_now = cash + shares * price_now
                target_value = equity_now * plan_pct / 100.0
                current_value = shares * price_now
                gap = max(0.0, target_value - current_value)
                if decision["action"] == "add":
                    # 超B 加仓：按配置比例补足到目标仓位（100% 即补满）
                    amount = gap * float(decision["ratio"]) if decision.get("ratio") is not None else gap
                elif decision["action"] == "probe":
                    amount = max(0.0, target_value * 0.25 - current_value)
                else:
                    amount = gap * float(decision["ratio"]) if decision.get("ratio") is not None else 0.0
                if amount > 0:
                    do_buy(index, price_now, amount, decision["label"])
        elif decision["action"] == "zone" and params.use_zone_entry:
            if params.execution == "next_open":
                pending = decision
            else:
                equity_now = cash + shares * price_now
                target_value = equity_now * plan_pct / 100.0
                current_value = shares * price_now
                amount = max(0.0, target_value - current_value) * float(decision["ratio"] or 0.5)
                if amount > 0:
                    do_buy(index, price_now, amount, decision["label"])

        # 2.5) 按趋势线安排策略：短期趋势线穿越长期趋势线时的加减仓
        # 信号决策优先：信号已给出卖出动作时不再叠加趋势加仓；
        # 趋势减仓是风控，本根已有卖出动作时不重复执行。
        if params.use_trend_cross:
            cross = _detect_trend_cross(
                bar,
                bars[index - 1] if index > 0 else None,
                params.cross_basis,
            )
            if cross == "down" and params.cross_down_pct < 0 and shares > 0:
                if decision["action"] not in {"clear", "reduce"}:
                    cross_buys += 0
                    cross_sells += 1
                    cross_label = f"下穿长期趋势线（减仓 {abs(params.cross_down_pct):g}%）"
                    if params.execution == "next_open":
                        pending = {
                            "action": "reduce",
                            "ratio": abs(params.cross_down_pct) / 100.0,
                            "label": cross_label,
                        }
                    else:
                        do_sell(
                            index,
                            price_now,
                            abs(params.cross_down_pct) / 100.0,
                            cross_label,
                        )
            elif cross == "up" and params.cross_up_pct > 0:
                # 本根没有别的买入动作时才执行趋势加仓，避免重复建仓
                if decision["action"] not in {"buy", "probe", "add", "zone"}:
                    trend_ok = (
                        not params.trend_filter
                        or _trend_allows_buy(bar, bars[index - 1] if index > 0 else None)
                    )
                    if trend_ok:
                        cross_buys += 1
                        cross_label = f"上穿长期趋势线（加仓 {params.cross_up_pct:g}%）"
                        if params.execution == "next_open":
                            pending = {
                                "action": "buy",
                                "ratio": params.cross_up_pct / 100.0,
                                "label": cross_label,
                            }
                        else:
                            equity_now = cash + shares * price_now
                            target_value = equity_now * plan_pct / 100.0
                            current_value = shares * price_now
                            amount = (
                                max(0.0, target_value - current_value)
                                * params.cross_up_pct
                                / 100.0
                            )
                            if amount > 0:
                                do_buy(index, price_now, amount, cross_label)

        # 3) 收盘结算
        equity = cash + shares * price_now
        if shares > 0:
            bars_in_market += 1
        equity_curve.append(
            {
                "date": bar["date"],
                "equity": round(equity, 2),
                "cash": round(cash, 2),
                "shares": round(shares, 0),
                "close": price_now,
                "position": shares > 0,
            }
        )

    # 回测结束仍持仓：按最后收盘价平掉，便于统计
    if shares > 0 and open_trade is not None:
        last_index = len(bars) - 1
        last_price = float(bars[last_index]["close"])
        do_sell(last_index, last_price, 1.0, "回测结束平仓")
        equity_curve[-1]["equity"] = round(cash, 2)
        equity_curve[-1]["shares"] = 0.0
        equity_curve[-1]["position"] = False

    metrics = _metrics(equity_curve, trades, bars, params)
    first_close = float(bars[0]["close"]) if bars else 0.0
    benchmark_curve = [
        {
            "date": point["date"],
            "value": round((point["close"] / first_close - 1) * 100, 4) if first_close else 0.0,
        }
        for point in equity_curve
    ]
    return {
        "code": item["code"],
        "name": item.get("name") or item["code"],
        "market": item.get("market"),
        "bars": len(bars),
        "start": bars[0]["date"] if bars else None,
        "end": bars[-1]["date"] if bars else None,
        "plan": track._plan_payload(item),
        "planPositionPct": round(plan_pct, 1),
        "equity": equity_curve,
        "benchmarkCurve": benchmark_curve,
        "events": events,
        "trades": trades,
        "metrics": metrics,
        "exposure": round(bars_in_market / len(bars) * 100, 1) if bars else 0.0,
        "realizedPnl": round(realized_total, 2),
        "blockedBuys": blocked_buys,
        "crossBuys": cross_buys,
        "crossSells": cross_sells,
    }


def _hold_days(bars: list[dict], entry_date: str, exit_date: str) -> int:
    for index, bar in enumerate(bars):
        if bar["date"] == exit_date:
            for back in range(index, -1, -1):
                if bars[back]["date"] == entry_date:
                    return index - back
            return index
    return 0


def _max_drawdown(curve: list[dict]) -> float:
    peak = None
    worst = 0.0
    for point in curve:
        equity = point["equity"]
        if peak is None or equity > peak:
            peak = equity
        if peak:
            drawdown = (equity / peak - 1) * 100
            if drawdown < worst:
                worst = drawdown
    return round(worst, 2)


def _metrics(
    curve: list[dict],
    trades: list[dict],
    bars: list[dict],
    params: BacktestParams,
) -> dict:
    initial = params.initial_capital
    final = curve[-1]["equity"] if curve else initial
    total_return = (final / initial - 1) * 100 if initial else 0.0
    days = len(curve)
    annual = None
    if days > 0 and initial > 0 and final > 0:
        annual = ((final / initial) ** (TRADING_DAYS_PER_YEAR / days) - 1) * 100

    wins = [trade for trade in trades if (trade.get("pnl") or 0) > 0]
    losses = [trade for trade in trades if (trade.get("pnl") or 0) < 0]
    avg_win = sum(trade["pnl"] for trade in wins) / len(wins) if wins else None
    avg_loss = sum(trade["pnl"] for trade in losses) / len(losses) if losses else None

    benchmark = None
    if bars:
        # 与策略同口径：都从首根收盘起算，保证两条曲线起点都在 0%
        first = float(bars[0]["close"])
        last = float(bars[-1]["close"])
        if first > 0:
            rate = params.cost_bps / 10000.0
            benchmark = (last / first * (1 - rate) * (1 - rate) - 1) * 100

    return {
        "initialCapital": round(initial, 2),
        "finalEquity": round(final, 2),
        "totalReturn": round(total_return, 2),
        "annualReturn": round(annual, 2) if annual is not None else None,
        "maxDrawdown": _max_drawdown(curve),
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "winRate": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "avgWin": round(avg_win, 2) if avg_win is not None else None,
        "avgLoss": round(avg_loss, 2) if avg_loss is not None else None,
        "avgHoldDays": (
            round(sum(trade.get("holdDays") or 0 for trade in trades) / len(trades), 1)
            if trades
            else None
        ),
        "benchmarkReturn": round(benchmark, 2) if benchmark is not None else None,
        "excessReturn": (
            round(total_return - benchmark, 2) if benchmark is not None else None
        ),
    }


# --------------------------------------------------------------------------- #
# 组合汇总
# --------------------------------------------------------------------------- #
def _portfolio(items: list[dict], params: BacktestParams) -> dict:
    if not items:
        return {"dates": [], "strategy": [], "benchmark": [], "metrics": {}}

    dates: list[str] = []
    for item in items:
        for point in item["equity"]:
            if point["date"] not in dates:
                dates.append(point["date"])
    dates.sort()

    initial = params.initial_capital
    strategy: list[float] = []
    benchmark: list[float] = []
    equity_curve: list[dict] = []
    for day in dates:
        values = []
        bench_values = []
        for item in items:
            point = next((p for p in item["equity"] if p["date"] == day), None)
            if point is None:
                continue
            values.append(point["equity"])
            bench = next((b for b in item.get("benchmarkCurve", []) if b["date"] == day), None)
            if bench is not None:
                bench_values.append(bench["value"])
        average = sum(values) / len(values) if values else initial
        # 策略与基准统一成「相对起点的涨跌幅」，0% 就是起点，两条线共用零轴
        strategy.append(round((average / initial - 1) * 100, 4))
        benchmark.append(round(sum(bench_values) / len(bench_values), 4) if bench_values else 0.0)
        equity_curve.append({"date": day, "equity": round(average, 2)})

    total_return = strategy[-1] if strategy else 0.0
    days = len(dates)
    annual = ((1 + total_return / 100) ** (TRADING_DAYS_PER_YEAR / days) - 1) * 100 if days else None
    bench_final = benchmark[-1] if benchmark else 0.0

    return {
        "dates": dates,
        "strategy": strategy,
        "benchmark": benchmark,
        "metrics": {
            "totalReturn": round(total_return, 2),
            "annualReturn": round(annual, 2) if annual is not None else None,
            "maxDrawdown": _max_drawdown(equity_curve),
            "benchmarkReturn": round(bench_final, 2),
            "excessReturn": round(total_return - bench_final, 2),
            "stocks": len(items),
        },
    }


# --------------------------------------------------------------------------- #
# 对外入口
# --------------------------------------------------------------------------- #
def _normalize_date(value, label: str) -> str | None:
    """校验 YYYY-MM-DD 日期串，返回规范化后的值；空值表示不限。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValidationError(f"{label}格式应为 YYYY-MM-DD：{text}") from exc
    return parsed.isoformat()


def _slice_range(bars: list[dict], start: str | None, end: str | None) -> list[dict]:
    """按日期区间截取逐柱数据。

    指标是在全量历史上算完再截断的：这样区间起点处的均线 / KDJ 仍由区间
    之前的历史算出，信号口径与长期跟踪页一致，且不引入未来函数。
    """
    out = bars
    if start:
        out = [bar for bar in out if str(bar["date"]) >= start]
    if end:
        out = [bar for bar in out if str(bar["date"]) <= end]
    return out


def _coverage(db, series_id: str) -> dict:
    """回测可用数据的覆盖度：归档档案 + SQLite 热数据合并后的实际区间。"""
    rows = db.candles_for_backtest(series_id)
    if not rows:
        return {"rows": 0, "firstDate": None, "lastDate": None}
    return {
        "rows": len(rows),
        "firstDate": rows[0]["date"],
        "lastDate": rows[-1]["date"],
    }


def _manual_item(db, raw_code: str) -> dict | None:
    """手动输入的代码：本地已有日线就返回一个最小化的标的描述。

    不在跟踪列表里 → 没有买卖计划，回测时只按指标信号决策。
    """
    code = str(raw_code or "").strip()
    if not code:
        return None
    try:
        info = klines.normalize(code)
    except ValidationError:
        return None
    sid = track.series_id(info["code"])
    coverage = _coverage(db, sid)
    if not coverage.get("rows"):
        return None
    return {
        "code": info["code"],
        "name": info["code"],
        "market": info["market"],
        "currency": info["currency"],
        "board": info["board"],
        "buy_low": None,
        "buy_high": None,
        "add_price": None,
        "target1": None,
        "target2": None,
        "stop_price": None,
        "plan_position": None,
        "position_pct": None,
        "cost": None,
        "status": "watch",
        "group_id": None,
        "manual": True,
    }


def run(
    db,
    codes: list[str] | None = None,
    params: BacktestParams | None = None,
) -> dict:
    params = params or BacktestParams()
    if params.execution not in EXEC_MODES:
        raise ValidationError(f"成交假设只能是：{' / '.join(EXEC_MODES)}")
    if params.initial_capital <= 0:
        raise ValidationError("初始资金必须大于 0")
    if not 0 < params.position_pct <= 100:
        raise ValidationError("目标仓位必须在 0 ~ 100 之间")

    start = _normalize_date(params.start_date, "开始日期")
    end = _normalize_date(params.end_date, "结束日期")
    if start and end and start > end:
        raise ValidationError("开始日期不能晚于结束日期")

    items = db.track_items()
    if codes:
        wanted = {str(code).strip() for code in codes if str(code).strip()}
        items = [item for item in items if item["code"] in wanted]
        # 手动输入的代码：不在跟踪列表里，但本地已有日线的照样可以回测
        # （买卖计划为空 → 只按指标信号决策）
        known = {item["code"] for item in items}
        for raw in sorted(wanted - known):
            extra = _manual_item(db, raw)
            if extra is not None:
                items.append(extra)
    if not items:
        raise ValidationError("没有可回测的标的：请从下拉框选择跟踪标的，或手动输入本地已有日线的代码")

    results: list[dict] = []
    skipped: list[dict] = []
    settings = track.settings()
    used_series: list[str] = []
    for item in items:
        sid = track.series_id(item["code"])
        rows = db.candles_for_backtest(sid)
        if not rows:
            skipped.append({"code": item["code"], "name": item.get("name"), "reason": "本地没有日线数据"})
            continue
        analysis = indicator.analyze(rows, settings, wide=track._wide(item))
        # 用指标引擎输出的逐柱数据（含 flags），决策才能拿到信号
        bars = _slice_range(analysis["bars"], start, end)
        if len(bars) < params.min_bars:
            skipped.append(
                {
                    "code": item["code"],
                    "name": item.get("name"),
                    "reason": (
                        f"区间内日线不足 {params.min_bars} 根"
                        if (start or end)
                        else f"日线不足 {params.min_bars} 根"
                    ),
                }
            )
            continue
        results.append(_simulate(item, bars, params))
        used_series.append(sid)

    portfolio = _portfolio(results, params)

    # 回测只读本地 SQLite（零外部请求），指纹用于确认「同一份数据 + 同一组
    # 参数 = 同一份结论」，并把这次运行留档。
    fingerprint = {}
    recorder = getattr(db, "data_fingerprint", None)
    if callable(recorder):
        fingerprint = recorder(used_series)

    payload = {
        "params": {
            "initialCapital": params.initial_capital,
            "positionPct": params.position_pct,
            "execution": params.execution,
            "executionLabel": EXEC_MODES[params.execution],
            "costBps": params.cost_bps,
            "useZoneEntry": params.use_zone_entry,
            "minBars": params.min_bars,
            "startDate": start,
            "endDate": end,
            "trendFilter": params.trend_filter,
            "signalRatios": {
                "s1Pct": round(params.s1_pct, 2),
                "b1Pct": round(params.b1_pct, 2),
                "addPct": round(params.add_pct, 2),
                "reducePct": round(params.reduce_pct, 2),
            },
            "trendCross": {
                "enabled": params.use_trend_cross,
                "downPct": round(params.cross_down_pct, 2),
                "upPct": round(params.cross_up_pct, 2),
                "basis": params.cross_basis,
            },
        },
        "items": results,
        "skipped": skipped,
        "portfolio": portfolio,
        "dataSource": "本地 SQLite（回测不发任何外部请求）",
        "fingerprint": fingerprint,
    }

    recorder_run = getattr(db, "record_backtest_run", None)
    if callable(recorder_run) and fingerprint:
        summary = {
            "portfolio": portfolio.get("metrics", {}),
            "items": [
                {
                    "code": entry["code"],
                    "name": entry.get("name"),
                    "bars": entry.get("bars"),
                    "start": entry.get("start"),
                    "end": entry.get("end"),
                    "metrics": entry.get("metrics"),
                }
                for entry in results
            ],
            "skipped": skipped,
        }
        try:
            run_id = recorder_run(payload["params"], summary, fingerprint)
        except Exception:  # noqa: BLE001 - 留档失败不影响回测本身
            run_id = None
        if run_id:
            payload["runId"] = run_id

    return payload
