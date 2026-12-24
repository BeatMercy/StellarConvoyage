"""生成 ANT（Anthropic）日K + 指标图，输入为 ant_daily.csv 与 ant_indicators.csv。"""
from __future__ import annotations

import csv
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
W, H = 1440, 1260
BG = (250, 250, 249)
TEXT = (31, 35, 40)
MUTED = (110, 117, 125)
GRID = (230, 232, 235)
UP = (214, 66, 66)
DOWN = (38, 150, 98)
MA5C = (240, 140, 0)
MA10C = (28, 126, 214)
BASEC = (121, 80, 242)
KC = (240, 140, 0)
DC = (28, 126, 214)
JC = (186, 70, 210)
FONT = "C:/Windows/Fonts/msyh.ttc"
FONT_B = "C:/Windows/Fonts/msyhbd.ttc"


def font(size: int, bold: bool = False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def fmt(v, digits=2):
    if v in (None, ""):
        return "-"
    return f"{float(v):.{digits}f}"


def load():
    with (HERE / "ant_indicators.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        for k in ("open", "high", "low", "close", "volume", "ma5", "ma10", "base",
                  "dif", "dea", "macd", "k", "d", "j", "rsi6", "rsi12", "volMa5"):
            r[k] = None if r[k] == "" else float(r[k])
    return rows


def dashed_line(draw, p1, p2, color, width=1, dash=6, gap=5):
    (x1, y1), (x2, y2) = p1, p2
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        return
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        draw.line(
            [(x1 + dx * pos / length, y1 + dy * pos / length),
             (x1 + dx * end / length, y1 + dy * end / length)],
            fill=color, width=width,
        )
        pos += dash + gap


def main():
    rows = load()
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    n = len(rows)
    X0, X1 = 92, 1352
    slot = (X1 - X0) / n
    xc = [X0 + slot * (i + 0.5) for i in range(n)]
    body_w = 26

    def yscale(vmin, vmax, top, bottom, pad=0.08):
        span = (vmax - vmin) or 1.0
        lo, hi = vmin - span * pad, vmax + span * pad
        return lambda v: bottom - (v - lo) / (hi - lo) * (bottom - top), lo, hi

    # ---------- 标题 ----------
    d.text((48, 28), "Anthropic · ANT (NASDAQ) 日K 与指标", font=font(30, True), fill=TEXT)
    d.text(
        (48, 72),
        "上市 18 个交易日 · IPO 2026-11-19 @ $83 · 截至 2026-12-15 盘中（美东约 10:34，非收盘价）· 数据：东方财富",
        font=font(15), fill=MUTED,
    )
    last = rows[-1]
    chip = f"现价 {fmt(last['close'])}   {float(last['changePct']):+.2f}%"
    cw = d.textlength(chip, font=font(22, True))
    d.rounded_rectangle([W - 48 - cw - 36, 30, W - 48, 74], radius=10, fill=(253, 236, 236))
    d.text((W - 48 - cw - 18, 38), chip, font=font(22, True), fill=UP)

    # ---------- 1. 价格 ----------
    ptop, pbot = 148, 590
    lows = [r["low"] for r in rows]
    highs = [r["high"] for r in rows]
    yprice, plo, phi = yscale(min(lows), max(highs), ptop, pbot)
    d.text((48, 112), "价格（USD，前复权）", font=font(16, True), fill=TEXT)
    # 图例
    legend_x = 300
    for label, color in (("MA5", MA5C), ("MA10", MA10C), ("短期底部 EMA(EMA(C,10),10)", BASEC)):
        d.line([(legend_x, 121), (legend_x + 26, 121)], fill=color, width=3)
        d.text((legend_x + 34, 112), label, font=font(14), fill=MUTED)
        legend_x += 70 + d.textlength(label, font=font(14))
    # 网格与价格刻度
    for i in range(5):
        price = phi - (phi - plo) * i / 4
        y = yprice(price)
        d.line([(X0, y), (X1, y)], fill=GRID, width=1)
        d.text((X1 + 10, y - 9), f"{price:.0f}", font=font(14), fill=MUTED)
    for i, r in enumerate(rows):
        x = xc[i]
        color = UP if r["close"] >= r["open"] else DOWN
        d.line([(x, yprice(r["high"])), (x, yprice(r["low"]))], fill=color, width=2)
        yo, ycl = yprice(r["open"]), yprice(r["close"])
        top, bot = min(yo, ycl), max(yo, ycl)
        if bot - top < 2:
            bot = top + 2
        d.rectangle([x - body_w / 2, top, x + body_w / 2, bot], fill=color)
    for key, color in (("ma5", MA5C), ("ma10", MA10C), ("base", BASEC)):
        pts = [(xc[i], yprice(r[key])) for i, r in enumerate(rows) if r[key] is not None]
        if len(pts) >= 2:
            d.line(pts, fill=color, width=3, joint="curve")
    # 标记最新高点
    hi_i = max(range(n), key=lambda i: rows[i]["high"])
    if hi_i == n - 1:
        hx, hy = xc[hi_i], yprice(rows[hi_i]["high"])
        d.ellipse([hx - 4, hy - 4, hx + 4, hy + 4], fill=UP)
        d.text((hx - 118, hy - 30), "131.84 上市以来新高", font=font(13, True), fill=UP)

    # ---------- 2. 成交量 ----------
    vtop, vbot = 660, 782
    d.text((48, 618), "成交量（百万股）", font=font(16, True), fill=TEXT)
    vmax = max(r["volume"] for r in rows) / 1e6
    yvol = lambda v: vbot - v / (vmax * 1.1) * (vbot - vtop)
    for i in range(3):
        val = vmax * 1.1 * i / 2
        y = yvol(val)
        d.line([(X0, y), (X1, y)], fill=GRID, width=1)
        d.text((X1 + 10, y - 9), f"{val:.0f}", font=font(14), fill=MUTED)
    for i, r in enumerate(rows):
        color = UP if r["close"] >= r["open"] else DOWN
        x = xc[i]
        d.rectangle([x - body_w / 2, yvol(r["volume"] / 1e6), x + body_w / 2, vbot], fill=color)
    pts = [(xc[i], yvol(r["volMa5"] / 1e6)) for i, r in enumerate(rows) if r["volMa5"] is not None]
    if len(pts) >= 2:
        d.line(pts, fill=(120, 120, 130), width=2, joint="curve")
    d.text((X1 - 240, 622), "灰线：成交量 MA5", font=font(13), fill=MUTED)

    # ---------- 3. MACD ----------
    mtop, mbot = 858, 996
    d.text((48, 812), "MACD(12,26,9)", font=font(16, True), fill=TEXT)
    d.text((176, 815), f"DIF {fmt(last['dif'],3)}   DEA {fmt(last['dea'],3)}   MACD {fmt(last['macd'],3)}   （样本仅 18 根，参考性有限）",
           font=font(14), fill=MUTED)
    mvmax = max(abs(r["dif"]) for r in rows + [{"dif": 0}])
    mvmax = max(mvmax, max(abs(r["dea"]) for r in rows + [{"dea": 0}]))
    mvmax = max(mvmax, max(abs(r["macd"]) for r in rows + [{"macd": 0}]))
    ymid = (mtop + mbot) / 2
    ymacd = lambda v: ymid - v / (mvmax * 1.15) * (mbot - mtop) / 2
    d.line([(X0, ymid), (X1, ymid)], fill=(190, 193, 198), width=1)
    for v in (mvmax, -mvmax):
        y = ymacd(v)
        d.line([(X0, y), (X1, y)], fill=GRID, width=1)
        d.text((X1 + 10, y - 9), f"{v:.0f}", font=font(13), fill=MUTED)
    for i, r in enumerate(rows):
        x = xc[i]
        y = ymacd(r["macd"])
        color = UP if r["macd"] >= 0 else DOWN
        d.rectangle([x - body_w / 2, min(y, ymid), x + body_w / 2, max(y, ymid)], fill=color)
    for key, color in (("dif", (240, 140, 0)), ("dea", (28, 126, 214))):
        pts = [(xc[i], ymacd(r[key])) for i, r in enumerate(rows)]
        d.line(pts, fill=color, width=2, joint="curve")

    # ---------- 4. KDJ ----------
    ktop, kbot = 1064, 1178
    d.text((48, 1018), "KDJ(9,3,3)", font=font(16, True), fill=TEXT)
    d.text((160, 1021),
           f"K {fmt(last['k'])}   D {fmt(last['d'])}   J {fmt(last['j'])}   （12-14 收盘：K {fmt(rows[-2]['k'])} / D {fmt(rows[-2]['d'])} / J {fmt(rows[-2]['j'])}）",
           font=font(14), fill=MUTED)
    ykdj = lambda v: kbot - v / 100 * (kbot - ktop)
    for v in (20, 50, 80):
        y = ykdj(v)
        if v == 50:
            d.line([(X0, y), (X1, y)], fill=GRID, width=1)
        else:
            dashed_line(d, (X0, y), (X1, y), (200, 203, 208), 1)
        d.text((X1 + 10, y - 9), str(v), font=font(13), fill=MUTED)
    for key, color in (("k", KC), ("d", DC), ("j", JC)):
        pts = [(xc[i], ykdj(r[key])) for i, r in enumerate(rows) if r[key] is not None]
        if len(pts) >= 2:
            d.line(pts, fill=color, width=2, joint="curve")
    # x 轴日期
    for i, r in enumerate(rows):
        label = r["date"][5:]
        if i % 2 == 0:
            d.text((xc[i] - 18, kbot + 6), label, font=font(12), fill=MUTED)

    # 底部说明
    d.text(
        (48, H - 26),
        "注：MA20/MA24/BBI/长期趋势因上市时间短、样本不足暂不可计算；MACD、RSI 在初期同样有偏差。数据仅供研究，不构成投资建议。",
        font=font(13), fill=MUTED,
    )
    out = HERE / "ant_chart.png"
    img.save(out)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
