"""Collect design data for the report into report/data/design.json: final OP table, sizes, CMFB loop gain
(Middlebrook double injection) at tt and over the 45 PVT corners, layout iteration diagnostics."""
import json, os, sys
import numpy as np
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, "/foss/designs/sky130_tele_ota/scripts")
import design as D

P = D.PROJ
OUT = f"{P}/report/data"
os.makedirs(OUT, exist_ok=True)
CORNERS = [(c, t, v) for c in ("tt", "ss", "ff", "sf", "fs") for t in (-40, 27, 125) for v in (1.62, 1.8, 1.98)]


def cm_corner(a):
    c, t, v = a
    r = D.tb_cmloop(D.FINAL, c, t, v)
    return dict(corner=c, temp=t, vdd=v, T0=r.get("T0"), UGB=r.get("UGB"), PM=r.get("PM"))


def op_corner(a):
    c, t, v = a
    r, _ = D.tb_op(D.FINAL, c, t, v)
    mg = D.margins(r)
    return dict(corner=c, temp=t, vdd=v, margins=mg, xa=r.get("v(xa)"), ya=r.get("v(ya)"),
                tail=r.get("v(tail)"), vbnc=r.get("v(vbnc)"), vbpc=r.get("v(vbpc)"))


if __name__ == "__main__":
    r, _ = D.tb_op(D.FINAL)
    op = {m: {k: r[m.upper()][k] for k in ("id", "vgs", "vds", "vdsat", "vth", "gm", "gds")} for m in D.TOPO}
    nodes = {k: v for k, v in r.items() if k.startswith(("v(", "i("))}
    cm = D.tb_cmloop(D.FINAL)
    f, T = cm["f"], cm["T"]
    curve = dict(f=[float(x) for x in f], mag=[float(x) for x in 20 * np.log10(np.abs(T))],
                 ph=[float(x) for x in np.unwrap(np.angle(T)) * 180 / np.pi])
    with ProcessPoolExecutor(24) as ex:
        cmc = list(ex.map(cm_corner, CORNERS))
        opc = list(ex.map(op_corner, CORNERS))
    out = dict(op=op, nodes=nodes, final=D.FINAL, base=D.BASE, topo=D.TOPO, lvt=sorted(D.LVT),
               pins=D.PINS, vicm=D.VICM, vocm=D.vocm_for(D.VDD), groups=D.GROUPS,
               cmloop=dict(T0=cm["T0"], UGB=cm["UGB"], PM=cm["PM"], curve=curve, corners=cmc),
               op_corners=opc)
    json.dump(out, open(f"{OUT}/design.json", "w"), indent=1)
    pm = [x["PM"] for x in cmc if x["PM"]]; ug = [x["UGB"] for x in cmc if x["UGB"]]; t0 = [x["T0"] for x in cmc]
    print(f"CM loop tt: T0={cm['T0']:.1f} dB UGB={cm['UGB']/1e6:.2f} MHz PM={cm['PM']:.1f}")
    print(f"CM loop corners: T0 {min(t0):.1f}..{max(t0):.1f} dB, UGB {min(ug)/1e6:.2f}..{max(ug)/1e6:.2f} MHz, "
          f"PM {min(pm):.1f}..{max(pm):.1f} deg ({len(pm)}/45)")
    worst = {}
    for x in opc:
        for m, v in x["margins"].items():
            if m not in worst or v < worst[m][0]:
                worst[m] = (v, f"{x['corner']}/{x['temp']}/{x['vdd']}")
    print("worst margins:", {m: (round(v, 3), c) for m, (v, c) in sorted(worst.items(), key=lambda kv: kv[1][0])[:10]})
