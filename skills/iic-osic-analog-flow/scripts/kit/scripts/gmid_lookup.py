#!/usr/bin/env python3
"""
gm/Id lookup on the curves produced by char.py (sim/char/char_n.txt, char_p.txt;
W = 4 um, |VDS| = 0.6 V, tt, 27 C, L = 0.15 0.5 1 2 4 um).

usage:
  gmid_lookup.py table [n|p]                         overview: Jd, gm/gds, fT, VGS vs gm/Id and L
  gmid_lookup.py size <n|p> <L_um> <gm/Id> <Id_uA>   size one device: W, gm, gds, ro, fT, VGS, Vdsat-ish
  gmid_lookup.py curve <n|p> <L_um>                  gm/Id, Jd, gm/gds, fT along the VGS sweep

L values between the characterized lengths are interpolated in log(L). Results are first-cut
numbers: always confirm the operating point in the real circuit (design.py op), because VDS, body
effect and the finger count shift them.
"""
import math
import os
import sys
import numpy as np

PROJ = os.environ.get("PROJ", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LS = [0.15, 0.5, 1.0, 2.0, 4.0]
WCHAR = 4.0


def load(dev):
    fn = f"{PROJ}/sim/char/char_{dev}.txt"
    if not os.path.exists(fn):
        sys.exit(f"{fn} not found: run scripts/char.py first")
    d = np.loadtxt(fn)
    vg = np.abs(d[:, 0])
    data = np.abs(d[:, 1::2].reshape(len(vg), len(LS), 5))   # id gm gds vth cgg
    curves = {}
    for k, L in enumerate(LS):
        idd, gm, gds, vth, cgg = (data[:, k, i] for i in range(5))
        ok = idd > 1e-10
        curves[L] = dict(vgs=vg[ok], gmid=gm[ok] / idd[ok], jd=idd[ok] / WCHAR, av=gm[ok] / np.maximum(gds[ok], 1e-15),
                         ft=gm[ok] / (2 * math.pi * np.maximum(cgg[ok], 1e-18)), vth=float(np.median(vth[vg > 0.9])))
    return curves


def at_gmid(c, target):
    """Values where gm/Id falls to `target` on the inversion side of the gm/Id peak."""
    k = int(np.argmax(c["gmid"]))
    g = c["gmid"][k:]
    if target > g[0]:
        return None   # above the weak-inversion limit for this L
    idx = np.argsort(g)
    out = {}
    for key in ("vgs", "jd", "av", "ft"):
        y = c[key][k:]
        yy = np.log(y) if key in ("jd", "av", "ft") else y
        v = np.interp(target, g[idx], yy[idx])
        out[key] = math.exp(v) if key in ("jd", "av", "ft") else v
    out["vth"] = c["vth"]
    return out


def lookup(curves, L, target):
    if L in curves:
        return at_gmid(curves[L], target)
    lo = max([x for x in LS if x < L], default=LS[0])
    hi = min([x for x in LS if x > L], default=LS[-1])
    a, b = at_gmid(curves[lo], target), at_gmid(curves[hi], target)
    if a is None or b is None:
        return None
    t = (math.log(L) - math.log(lo)) / (math.log(hi) - math.log(lo))
    r = {}
    for key in a:
        if key in ("jd", "av", "ft"):
            r[key] = math.exp((1 - t) * math.log(a[key]) + t * math.log(b[key]))
        else:
            r[key] = (1 - t) * a[key] + t * b[key]
    return r


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "table":
        devs = sys.argv[2:] or ["n", "p"]
        for dev in devs:
            cv = load(dev)
            print(f"\n{dev}fet_01v8  (Jd uA/um | gm/gds | fT GHz | VGS V)   Vth: " +
                  ", ".join(f"L={L}:{cv[L]['vth']:.2f}" for L in LS))
            print("gm/Id " + "".join(f"| L={L:<4}                       " for L in LS))
            for g in (6, 8, 10, 12, 14, 16, 18, 20):
                row = f"{g:5d} "
                for L in LS:
                    r = at_gmid(cv[L], g)
                    row += "| " + ("   (weak-inversion limit)    " if r is None else
                                   f"{r['jd']*1e6:7.3f} {r['av']:6.0f} {r['ft']/1e9:6.2f} {r['vgs']:5.2f} ")
                print(row)
    elif cmd == "size":
        dev, L, g, iua = sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
        r = lookup(load(dev), L, g)
        if r is None:
            sys.exit(f"gm/Id = {g} is beyond the weak-inversion limit at L = {L} um")
        idd = iua * 1e-6
        W = idd / r["jd"]
        gm = g * idd
        gds = gm / r["av"]
        print(f"{dev}fet_01v8 L={L} um, Id={iua} uA, gm/Id={g}:")
        print(f"  W     = {W:.2f} um   (Jd = {r['jd']*1e6:.3f} uA/um)")
        print(f"  gm    = {gm*1e6:.1f} uS, gds = {gds*1e6:.3f} uS, ro = {1/gds/1e3:.0f} kOhm, gm/gds = {r['av']:.0f}")
        print(f"  fT    = {r['ft']/1e9:.2f} GHz, VGS = {r['vgs']:.3f} V (Vth ~ {r['vth']:.2f} V at VDS=0.6 V)")
        print(f"  Vdsat ~ 2/(gm/Id) = {2/g:.3f} V  (strong-inversion estimate; keep VDS >= Vdsat + 0.1 V)")
    elif cmd == "curve":
        dev, L = sys.argv[2], float(sys.argv[3])
        c = load(dev)[L]
        for i in range(0, len(c["vgs"]), 12):
            print(f"VGS={c['vgs'][i]:.3f}  gm/Id={c['gmid'][i]:6.2f}  Jd={c['jd'][i]*1e6:9.4f} uA/um  "
                  f"gm/gds={c['av'][i]:7.1f}  fT={c['ft'][i]/1e9:7.3f} GHz")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
