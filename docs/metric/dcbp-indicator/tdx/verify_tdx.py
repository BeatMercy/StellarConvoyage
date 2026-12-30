# -*- coding: utf-8 -*-
"""用 Python 模拟「通达信语义」的 DCBP 副图公式，与 dcbp.js 的信号逐日对比。

通达信在信号日 i 只能看到截至 i 的数据，而重建版的 priceLow(j) 窗口是 [j-2, j+2]，
其中 j+2 = i+1 是未来一根。公式里改用 LLV(L,4)（即 [j-2, j+1]）近似，这里量化差异。
用法: python verify_tdx.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCRIPT = ROOT / "scripts" / "dcbp.js"


def load_csv(path):
    bars = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5 or parts[0] == "date":
            continue
        bars.append({
            "d": parts[0], "o": float(parts[1]), "h": float(parts[2]),
            "l": float(parts[3]), "c": float(parts[4]),
        })
    bars.sort(key=lambda b: b["d"])
    return bars


def ema(values, period):
    alpha = 2.0 / (period + 1.0)
    out = [0.0] * len(values)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def tdx_signals(bars, n=5, m=3, th=0.0, look=20, div=True):
    """逐行照搬通达信公式：DC、LOWCONF、PL、DIVOK、信号。"""
    total = len(bars)
    c = [b["c"] for b in bars]
    l = [b["l"] for b in bars]
    diff = [0.0] + [c[i] - c[i - 1] for i in range(1, total)]

    # U:=SUM(IF(DIFF>0,DIFF,0),N); D:=SUM(IF(DIFF<0,-DIFF,0),N); RAW:=(U-D)/(U+D);
    U = [0.0] * total
    D = [0.0] * total
    raw = [0.0] * total
    for i in range(total):
        su = 0.0
        sd = 0.0
        for k in range(n):
            j = i - k
            if j < 1:
                break
            v = diff[j]
            if v > 0:
                su += v
            else:
                sd += -v
        U[i] = su
        D[i] = sd
        s = su + sd
        raw[i] = 0.0 if s == 0 else (su - sd) / s
    dc = ema(raw, m)

    # LOWCONF:=REF(DC,1)<=REF(DC,2) AND REF(DC,1)<DC AND REF(DC,1)<0;
    lowconf = [False] * total
    for i in range(2, total):
        lowconf[i] = dc[i - 1] <= dc[i - 2] and dc[i - 1] < dc[i] and dc[i - 1] < 0

    # PL:=REF(BARSLAST(LOWCONF),1);
    bl = [0] * total
    last = -1
    for i in range(total):
        if lowconf[i]:
            last = i
        bl[i] = 0 if last < 0 else i - last
    pl = [0] * total
    for i in range(1, total):
        pl[i] = bl[i - 1]

    # LLV(L,5) 与 LLV(L,4)
    llv5 = [None] * total
    llv4 = [None] * total
    for i in range(total):
        if i >= 4:
            llv5[i] = min(l[i - 4:i + 1])
        if i >= 3:
            llv4[i] = min(l[i - 3:i + 1])

    sig = [False] * total
    for i in range(total):
        if not lowconf[i]:
            continue
        if not (dc[i] < 0):
            continue
        if not (dc[i] > dc[i - 1] + th):
            continue
        if not div:
            sig[i] = True
            continue
        # COUNT(LOWCONF, L+1) >= 2
        start = max(0, i - look)
        if sum(1 for k in range(start, i + 1) if lowconf[k]) < 2:
            continue
        if pl[i] > look - 1:
            continue
        ref_idx = i - pl[i] - 2
        if ref_idx < 0:
            continue
        # REF(DC,PL+2) < REF(DC,1)
        if not (dc[ref_idx] < dc[i - 1]):
            continue
        # LLV(L,4) < REF(LLV(L,5),PL)
        base_idx = i - pl[i]
        if base_idx < 0 or llv4[i] is None or llv5[base_idx] is None:
            continue
        if not (llv4[i] < llv5[base_idx]):
            continue
        sig[i] = True
    return [bars[i]["d"] for i in range(total) if sig[i]], dc


def js_signals(csv_path, *extra):
    out = subprocess.run(
        ["node", str(SCRIPT), str(csv_path), "--json", *extra],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return [s["date"] for s in json.loads(out.stdout)["signals"]]


def main():
    for name, fname in (("比亚迪", "byd.csv"), ("沪硅产业", "hgy.csv")):
        path = DATA / fname
        bars = load_csv(path)
        tdx, _ = tdx_signals(bars)
        js = js_signals(path)
        only_js = sorted(set(js) - set(tdx))
        only_tdx = sorted(set(tdx) - set(js))
        print(f"{name} DIV=1: dcbp.js {len(js)} 个, 通达信模拟 {len(tdx)} 个, 完全一致 {len(set(js) & set(tdx))} 个")
        print(f"   仅 dcbp.js: {only_js}")
        print(f"   仅通达信  : {only_tdx}")
        tdx0, _ = tdx_signals(bars, div=False)
        js0 = js_signals(path, "--no-div")
        print(f"{name} DIV=0: dcbp.js --no-div {len(js0)} 个, 通达信模拟 {len(tdx0)} 个, 完全一致: {sorted(tdx0) == sorted(js0)}")


if __name__ == "__main__":
    sys.exit(main())
