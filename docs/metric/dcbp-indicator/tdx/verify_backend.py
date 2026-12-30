# -*- coding: utf-8 -*-
"""校验服务端 indicator._dcbp 与 dcbp.js 的信号逐日一致（真实数据）。
用法: python3.11 verify_backend.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parents[2] / "backend"))
from valuemeasure.engine import indicator  # noqa: E402


def load_bars(path):
    bars = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5 or parts[0] == "date":
            continue
        bars.append({
            "date": parts[0], "open": float(parts[1]), "high": float(parts[2]),
            "low": float(parts[3]), "close": float(parts[4]), "volume": 0.0,
        })
    return bars


for name, fname in (("比亚迪", "byd.csv"), ("沪硅产业", "hgy.csv")):
    path = ROOT / "data" / fname
    bars = load_bars(path)
    result = indicator.analyze(bars)
    mine = [b["date"] for b in result["bars"] if b["dcbp"]]
    ref = json.loads(subprocess.run(
        ["node", str(ROOT / "scripts" / "dcbp.js"), str(path), "--json"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout)["signals"]
    ref_dates = [s["date"] for s in ref]
    print(f"{name}: 服务端 {len(mine)} 个 / dcbp.js {len(ref_dates)} 个 / 一致: {mine == ref_dates}")
    if mine != ref_dates:
        print("  仅服务端:", sorted(set(mine) - set(ref_dates)))
        print("  仅 dcbp.js:", sorted(set(ref_dates) - set(mine)))
    print("  latest.dc =", result["latest"]["dc"], " latest.dcbp =", result["latest"]["dcbp"])
