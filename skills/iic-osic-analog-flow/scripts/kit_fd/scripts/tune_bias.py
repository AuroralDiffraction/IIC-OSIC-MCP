#!/usr/bin/env python3
"""Sweep the cascode-bias diodes (MB5 L -> vbpc, MB7 W -> vbnc) and report, per setting, the worst
saturation margin of the key devices over seven PVT corners plus the A0 range.
usage: tune_bias.py [sizing.json]"""
import copy, itertools, json, sys
from concurrent.futures import ProcessPoolExecutor
import design as D

CORNERS = (("tt", 27, 1.8), ("ss", 125, 1.62), ("ff", -40, 1.98), ("ss", -40, 1.62),
           ("ff", 125, 1.98), ("sf", 27, 1.8), ("fs", 27, 1.8))
KEY = ["M0", "M1", "M3", "M5", "M7A", "M7B", "MB4", "MB6", "MC0A", "MC1", "MC2"]
SZ = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else D.FINAL
MB5L = (1.0, 1.15, 1.3, 1.5)
MB7W = (0.75, 0.6, 0.5)


def one(args):
    l5, w7, c, t, v = args
    sz = copy.deepcopy(SZ)
    sz["MB5"]["L"] = l5
    sz["MB7"]["W"] = w7
    r, _ = D.tb_op(sz, c, t, v)
    a = D.tb_ac(sz, c, t, v)
    mg = D.margins(r)
    return (l5, w7, c, t, v, a["A0"], a["GBW"], a["PM"], {m: mg[m] for m in KEY},
            r["v(vbpc)"], r["v(vbnc)"], r["v(xa)"], a["VOCM_ERR"])


if __name__ == "__main__":
    jobs = [(l5, w7, c, t, v) for l5, w7 in itertools.product(MB5L, MB7W) for c, t, v in CORNERS]
    with ProcessPoolExecutor(26) as ex:
        res = list(ex.map(one, jobs))
    for l5, w7 in itertools.product(MB5L, MB7W):
        rr = [r for r in res if r[0] == l5 and r[1] == w7]
        tt = rr[0]
        worst = {m: min(r[8][m] for r in rr) for m in KEY}
        a0 = [r[5] for r in rr if r[5] is not None]
        pm = [r[7] for r in rr if r[7] is not None]
        print(f"MB5 L={l5:4.2f} MB7 W={w7:4.2f} | tt: A0={tt[5]:.2f} GBW={tt[6]/1e6:.1f} vbpc={tt[9]:.3f} "
              f"vbnc={tt[10]:.3f} xa={tt[11]:.3f} | corners A0 {min(a0):.1f}..{max(a0):.1f} PMmin {min(pm):.1f} "
              f"cmerr max {max(abs(r[12]) for r in rr)*1e3:.1f}mV")
        print("      worst margin: " + " ".join(f"{m}:{worst[m]:.3f}" for m in KEY))
