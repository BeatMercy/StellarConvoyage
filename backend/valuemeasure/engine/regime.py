"""宏观「戴维斯双击 / 双杀」联动矩阵。

利率方向 × 盈利修正方向 → 九宫格状态机，用于给出宏观防御等级与策略建议。
"""

from __future__ import annotations

from ..config import EARNINGS_MOVE_THRESHOLD, RATE_MOVE_THRESHOLD_BP

RATE_LABELS = {1: "上行", 0: "持平", -1: "下行"}
EARNINGS_LABELS = {1: "上修", 0: "持平", -1: "下修"}

# (利率方向, 盈利方向) -> 状态
CELLS: dict[tuple[int, int], dict] = {
    (1, 1): {
        "code": "pure_derating",
        "label": "纯杀估值",
        "severity": 3,
        "tone": "warning",
        "headline": "利率上行 + 盈利上修：估值承压，但分子提供缓冲。",
        "strategy": "降低高久期暴露，向现金流与盈利上修确定性倾斜；不追高估值成长。",
        "alert": "分母冲击主导，警惕估值消化速度快于盈利兑现。",
    },
    (1, 0): {
        "code": "pure_derating",
        "label": "纯杀估值",
        "severity": 3,
        "tone": "warning",
        "headline": "利率上行 + 盈利持平：典型的分母驱动估值收缩。",
        "strategy": "压缩组合久期，提高价值与短久期资产权重，等待利率预期稳定。",
        "alert": "高估值成长股首当其冲，业绩坚挺者相对抗跌。",
    },
    (1, -1): {
        "code": "double_kill",
        "label": "戴维斯双杀",
        "severity": 4,
        "tone": "danger",
        "headline": "利率上行 + 盈利下修：估值与业绩同步塌陷。",
        "strategy": "启动最高等级宏观防御：降低权益仓位、提升现金与短债，严控杠杆。",
        "alert": "双杀风险已兑现，优先保护本金，避免抄底高久期资产。",
    },
    (0, 1): {
        "code": "earnings_driven",
        "label": "盈利驱动",
        "severity": 1,
        "tone": "opportunity",
        "headline": "利率持平 + 盈利上修：分子改善主导，估值温和扩张。",
        "strategy": "聚焦盈利上修广度最高的行业，适度提升组合风险预算。",
        "alert": "关注分子兑现的持续性，防止盈利预期透支。",
    },
    (0, 0): {
        "code": "neutral_watch",
        "label": "中性观望",
        "severity": 1,
        "tone": "neutral",
        "headline": "利率与盈利均处均衡态，市场等待新的方向性催化。",
        "strategy": "维持均衡配置，跟踪利率预期与盈利修正拐点。",
        "alert": "无显著宏观信号，控制仓位波动。",
    },
    (0, -1): {
        "code": "earnings_pressure",
        "label": "盈利承压",
        "severity": 2,
        "tone": "warning",
        "headline": "利率持平 + 盈利下修：分子走弱开始主导估值。",
        "strategy": "回避盈利下修行业，转向现金流稳定、抗周期资产。",
        "alert": "若利率随后上行，将快速切换至双杀状态。",
    },
    (-1, 1): {
        "code": "double_click",
        "label": "戴维斯双击",
        "severity": 1,
        "tone": "opportunity",
        "headline": "利率下行 + 盈利上修：分母与分子共振，最佳风险预算扩张窗口。",
        "strategy": "提升权益仓位与久期，优先配置高成长、高弹性资产。",
        "alert": "双击窗口通常伴随波动放大，注意节奏与止盈纪律。",
    },
    (-1, 0): {
        "code": "liquidity_repair",
        "label": "流动性估值修复",
        "severity": 1,
        "tone": "opportunity",
        "headline": "利率下行 + 盈利持平：流动性驱动的估值修复。",
        "strategy": "增加长久期资产权重，把握分母下行带来的估值弹性。",
        "alert": "修复行情依赖流动性持续宽松，跟踪预期差。",
    },
    (-1, -1): {
        "code": "recession_easing",
        "label": "衰退式宽松",
        "severity": 3,
        "tone": "warning",
        "headline": "利率下行 + 盈利下修：宽松对冲衰退，估值与基本面背离。",
        "strategy": "控制权益敞口，偏好防御与高质量现金流，等待盈利拐点。",
        "alert": "降息由衰退驱动时，估值修复难以抵消盈利下修。",
    },
}


def _direction(value: float, threshold: float) -> int:
    if value > threshold:
        return 1
    if value < -threshold:
        return -1
    return 0


def classify(
    *,
    rate_change_bp: float,
    earnings_change: float,
    rate_value: float | None = None,
    earnings_value: float | None = None,
) -> dict:
    """判定当前宏观联动状态。

    rate_change_bp: 无风险利率近期变化（bp）
    earnings_change: 盈利修正动量变化（百分点）
    """
    rate_dir = _direction(rate_change_bp, RATE_MOVE_THRESHOLD_BP)
    earnings_dir = _direction(earnings_change, EARNINGS_MOVE_THRESHOLD)
    cell = dict(CELLS[(rate_dir, earnings_dir)])

    matrix_rows = []
    for rate_direction in (1, 0, -1):
        cells = []
        for earnings_direction in (-1, 0, 1):
            item = CELLS[(rate_direction, earnings_direction)]
            cells.append(
                {
                    "rateDirection": rate_direction,
                    "earningsDirection": earnings_direction,
                    "label": item["label"],
                    "code": item["code"],
                    "severity": item["severity"],
                    "tone": item["tone"],
                    "active": rate_direction == rate_dir and earnings_direction == earnings_dir,
                }
            )
        matrix_rows.append(
            {
                "rateDirection": rate_direction,
                "rateLabel": RATE_LABELS[rate_direction],
                "cells": cells,
            }
        )

    return {
        "code": cell["code"],
        "label": cell["label"],
        "severity": cell["severity"],
        "tone": cell["tone"],
        "headline": cell["headline"],
        "strategy": cell["strategy"],
        "alert": cell["alert"],
        "rateDirection": rate_dir,
        "rateLabel": RATE_LABELS[rate_dir],
        "rateChangeBp": round(rate_change_bp, 2),
        "earningsDirection": earnings_dir,
        "earningsLabel": EARNINGS_LABELS[earnings_dir],
        "earningsChange": round(earnings_change, 3),
        "earningsValue": earnings_value,
        "rateValue": rate_value,
        "thresholds": {
            "rateMoveBp": RATE_MOVE_THRESHOLD_BP,
            "earningsMove": EARNINGS_MOVE_THRESHOLD,
        },
        "matrix": matrix_rows,
        "columns": [
            {"direction": -1, "label": "盈利下修"},
            {"direction": 0, "label": "盈利持平"},
            {"direction": 1, "label": "盈利上修"},
        ],
    }
