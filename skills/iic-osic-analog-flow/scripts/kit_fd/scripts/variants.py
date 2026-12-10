#!/usr/bin/env python3
"""Compare a few sizing variants: tt AC + CMFB loop, and AC at three hard corners."""
import json, sys
from concurrent.futures import ProcessPoolExecutor
import design as D

VARS = {
    "V1 Lpc1 Lps1":        dict(),
    "V2 Lpc1 Lps1.5":      dict(Lps=1.5),
    "V3 Lpc1.25 Lps1":     dict(Lpc=1.25),
    "V4 Lpc1.25 Lps1.5":   dict(Lpc=1.25, Lps=1.5),
    "V5 Lpc1 Lps2":        dict(Lps=2.0),
}
CORN = (("tt", 27, 1.8), ("ss", 125, 1.62), ("ff", -40, 1.98), ("ss", -40, 1.62), ("ff", 125, 1.98))


def job(a):
    name, c = a
    sz = D.scale(D.BASE, **VARS[name])
    if c == "cm":
        r = D.tb_cmloop(sz)
        return name, c, dict(CMPM=r.get("PM"), CMUGB=r.get("UGB"), T0=r.get("T0"))
    r = D.tb_ac(sz, *c)
    r.pop("log")
    return name, c, r


if __name__ == "__main__":
    jobs = [(n, c) for n in VARS for c in list(CORN) + ["cm"]]
    with ProcessPoolExecutor(26) as ex:
        res = list(ex.map(job, jobs))
    for n in VARS:
        rr = {str(c): r for nn, c, r in res if nn == n}
        tt = rr[str(CORN[0])]; cm = rr["cm"]
        a0 = [rr[str(c)]["A0"] for c in CORN]; g = [rr[str(c)]["GBW"] for c in CORN]; p = [rr[str(c)]["PM"] for c in CORN]
        print(f"{n:20s} tt A0={tt['A0']:.2f} GBW={tt['GBW']/1e6:.1f} PM={tt['PM']:.1f} P={tt['IDD']*1.8e6:.0f}uW "
              f"cmerr={tt['VOCM_ERR']*1e3:.1f}mV | CM T0={cm['T0']:.1f} UGB={cm['CMUGB']/1e6:.1f} PM={cm['CMPM']:.1f} | "
              f"corners A0 {min(a0):.1f}..{max(a0):.1f} GBW {min(g)/1e6:.1f}..{max(g)/1e6:.1f} PM>={min(p):.1f}")
        print("      " + "  ".join(f"{c[0]}/{c[1]}/{c[2]}:{rr[str(c)]['A0']:.1f}" for c in CORN))
