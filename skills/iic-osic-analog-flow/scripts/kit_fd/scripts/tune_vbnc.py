#!/usr/bin/env python3
"""Size the stacked vbnc diodes (MB7 top, MB8 bottom): xa and worst margins over 7 corners + A0 range."""
import copy, itertools, json
from concurrent.futures import ProcessPoolExecutor
import design as D

CORNERS = (("tt", 27, 1.8), ("ss", 125, 1.62), ("ff", -40, 1.98), ("ss", -40, 1.62),
           ("ff", 125, 1.98), ("sf", 27, 1.8), ("fs", 27, 1.8))
KEY = ["M0", "M1", "M3", "M5", "M7A", "MB6", "MB7", "MB8"]
SZ = json.load(open("final_sizing.json"))
OPTS = [(4, 8), (8, 8), (16, 8), (8, 16), (16, 16), (24, 24), (12, 24)]


def one(a):
    w7, w8, c, t, v = a
    sz = copy.deepcopy(SZ)
    sz["MB7"] = dict(W=w7, L=1.0, nf=1)
    sz["MB8"] = dict(W=w8, L=1.0, nf=1)
    r, _ = D.tb_op(sz, c, t, v)
    ac = D.tb_ac(sz, c, t, v)
    mg = D.margins(r)
    return (w7, w8, c, t, v, ac["A0"], ac["GBW"], {m: mg[m] for m in KEY}, r["v(xa)"], r["v(vbnc)"],
            r["M3"]["gm"] / r["M3"]["gds"])


if __name__ == "__main__":
    jobs = [(w7, w8, c, t, v) for w7, w8 in OPTS for c, t, v in CORNERS]
    with ProcessPoolExecutor(26) as ex:
        res = list(ex.map(one, jobs))
    for w7, w8 in OPTS:
        rr = [r for r in res if r[0] == w7 and r[1] == w8]
        worst = {m: min(r[7][m] for r in rr) for m in KEY}
        a0 = [r[5] for r in rr]
        print(f"MB7 W={w7:3} MB8 W={w8:3} | tt A0={rr[0][5]:.2f} xa={rr[0][8]:.3f} vbnc={rr[0][9]:.3f} | "
              f"A0 {min(a0):.1f}..{max(a0):.1f} | xa {min(r[8] for r in rr):.3f}..{max(r[8] for r in rr):.3f}")
        print("     corners A0: " + " ".join(f"{r[2]}/{r[3]}/{r[4]}:{r[5]:.1f}(M3 {r[10]:.0f})" for r in rr))
        print("     worst margin: " + " ".join(f"{m}:{worst[m]:.3f}" for m in KEY))
