#!/usr/bin/env python3
"""Gain optimization: channel-length sensitivity per device group, then a
combined search under constraints (PM >= 70 deg, GBW >= 40 MHz, area budget)."""
import itertools, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
import design as D

OUT = f"{D.PROJ}/sim/pre/opt"
os.makedirs(OUT, exist_ok=True)


def area(sz):
    return sum(p["W"] * p["L"] for p in sz.values())


def evaluate(Ls):
    sz = D.scale(D.BASE, **Ls)
    r = D.tb_ac(sz)
    return dict(Ls=Ls, A0=r["A0"], GBW=r["GBW"], PM=r["PM"], area=area(sz))


def sensitivity():
    base_L = {g: D.BASE[D.GROUPS[g][0]]["L"] for g in D.GROUPS}
    jobs = []
    for g in D.GROUPS:
        for f in (0.5, 0.75, 1.0, 1.5, 2.0, 3.0):
            L = round(base_L[g] * f, 3)
            if L < 0.15 or (g in ("Lps", "Lpc") and L < 0.35):
                continue
            jobs.append({g: L})
    with ProcessPoolExecutor(12) as ex:
        res = list(ex.map(evaluate, jobs))
    json.dump(res, open(f"{OUT}/sensitivity.json", "w"), indent=1)
    for r in res:
        (g, L), = r["Ls"].items()
        print(f"{g:4s} L={L:5.2f}  A0={r['A0']:6.2f} dB  GBW={r['GBW']/1e6:6.1f} MHz  "
              f"PM={r['PM']:5.1f}  area={r['area']:7.1f} um2")


def combined():
    grid = dict(Lin=[0.5, 1.0], Lps=[1.0, 1.5, 2.0, 3.0], Lpc=[0.5, 0.75, 1.0, 1.25], Lnc=[0.5, 1.0],
                Lnm=[1.0, 1.5, 2.0], Lnb=[1.0])
    keys = list(grid)
    jobs = [dict(zip(keys, v)) for v in itertools.product(*grid.values())]
    with ProcessPoolExecutor(12) as ex:
        res = list(ex.map(evaluate, jobs))
    json.dump(res, open(f"{OUT}/combined.json", "w"), indent=1)
    ok = [r for r in res if r["A0"] and r["PM"] and r["PM"] >= 70 and r["GBW"] >= 40e6]
    ok.sort(key=lambda r: -r["A0"])
    print(f"{len(ok)}/{len(res)} meet PM>=70, GBW>=40MHz. Top by gain:")
    for r in ok[:15]:
        print(f"A0={r['A0']:6.2f}  GBW={r['GBW']/1e6:5.1f}  PM={r['PM']:5.1f}  area={r['area']:7.0f}  {r['Ls']}")
    print("Pareto (gain vs area):")
    best = -1
    for r in sorted(ok, key=lambda r: r["area"]):
        if r["A0"] > best + 0.3:
            best = r["A0"]
            print(f"  area={r['area']:7.0f}  A0={r['A0']:6.2f}  GBW={r['GBW']/1e6:5.1f}  PM={r['PM']:5.1f}  {r['Ls']}")


if __name__ == "__main__":
    {"sens": sensitivity, "comb": combined}[sys.argv[1]]()
