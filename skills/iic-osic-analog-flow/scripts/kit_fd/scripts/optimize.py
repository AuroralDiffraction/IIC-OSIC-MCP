#!/usr/bin/env python3
"""Gain optimization for the telescopic OTA: channel-length sensitivity per device group, then a
combined grid search. Each candidate is checked at tt (A0, GBW, PM, CMFB loop PM) and at the two
extreme corners (ss/125C/1.62V, ff/-40C/1.98V) for A0 and PM.
usage: optimize.py sens | comb"""
import itertools, json, os, sys
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import design as D

OUT = f"{D.PROJ}/sim/pre/opt"
os.makedirs(OUT, exist_ok=True)
REF = D.BASE   # sizing whose L groups are scaled (bias diodes already tuned in BASE)


def area(sz):
    return sum(p["W"] * p["L"] for p in sz.values())


def evaluate(Ls, corners=True):
    sz = D.scale(REF, **Ls)
    r = D.tb_ac(sz)
    out = dict(Ls=Ls, A0=r["A0"], GBW=r["GBW"], PM=r["PM"], area=area(sz))
    cm = D.tb_cmloop(sz)
    out["CMPM"] = cm.get("PM")
    out["CMUGB"] = cm.get("UGB")
    if corners:
        a = D.tb_ac(sz, "ss", 125, 1.62)
        b = D.tb_ac(sz, "ff", -40, 1.98)
        out["A0min"] = min(x for x in (r["A0"], a["A0"], b["A0"]) if x is not None)
        out["PMmin"] = min(x for x in (r["PM"], a["PM"], b["PM"]) if x is not None)
        out["GBWmin"] = min(x for x in (r["GBW"], a["GBW"], b["GBW"]) if x is not None)
    return out


def _ev_nc(Ls):
    return evaluate(Ls, corners=False)


def sensitivity():
    base_L = {g: REF[D.GROUPS[g][0]]["L"] for g in D.GROUPS}
    jobs = []
    for g in D.GROUPS:
        for f in (0.5, 0.75, 1.0, 1.5, 2.0, 3.0):
            L = round(base_L[g] * f, 3)
            if L < 0.35 or L > 6:
                continue
            jobs.append({g: L})
    with ProcessPoolExecutor(26) as ex:
        res = list(ex.map(_ev_nc, jobs))
    json.dump(res, open(f"{OUT}/sensitivity.json", "w"), indent=1)
    for r in res:
        (g, L), = r["Ls"].items()
        print(f"{g:4s} L={L:5.2f}  A0={r['A0']:6.2f} dB  GBW={r['GBW']/1e6:6.1f} MHz  "
              f"PM={r['PM']:5.1f}  CM PM={r['CMPM'] or 0:5.1f} UGB={(r['CMUGB'] or 0)/1e6:5.1f}  area={r['area']:7.1f} um2")


GRID = dict(Lin=[1.0, 1.5], Lnc=[1.0, 1.5, 2.0], Lpc=[0.5, 0.75, 1.0], Lps=[1.0, 1.5, 2.0])


def combined():
    keys = list(GRID)
    jobs = [dict(zip(keys, v)) for v in itertools.product(*GRID.values())]
    with ProcessPoolExecutor(26) as ex:
        res = list(ex.map(evaluate, jobs))
    json.dump(res, open(f"{OUT}/combined.json", "w"), indent=1)
    ok = [r for r in res if r["A0"] and r["PMmin"] >= 65 and r["GBWmin"] >= 60e6 and (r["CMPM"] or 0) >= 60]
    ok.sort(key=lambda r: -r["A0min"])
    print(f"{len(ok)}/{len(res)} meet PMmin>=65, GBWmin>=60MHz, CM PM>=60. Top by worst-corner gain:")
    for r in ok[:15]:
        print(f"A0={r['A0']:6.2f} (min {r['A0min']:5.2f})  GBW={r['GBW']/1e6:5.1f} (min {r['GBWmin']/1e6:5.1f})  "
              f"PM={r['PM']:5.1f} (min {r['PMmin']:5.1f})  CMPM={r['CMPM']:5.1f}  area={r['area']:7.0f}  {r['Ls']}")
    print("Pareto (worst-corner gain vs area):")
    best = -1
    for r in sorted(ok, key=lambda r: r["area"]):
        if r["A0min"] > best + 0.3:
            best = r["A0min"]
            print(f"  area={r['area']:7.0f}  A0={r['A0']:6.2f} min={r['A0min']:6.2f}  GBW={r['GBW']/1e6:5.1f}  "
                  f"PMmin={r['PMmin']:5.1f}  CMPM={r['CMPM']:5.1f}  {r['Ls']}")


if __name__ == "__main__":
    {"sens": sensitivity, "comb": combined}[sys.argv[1]]()
