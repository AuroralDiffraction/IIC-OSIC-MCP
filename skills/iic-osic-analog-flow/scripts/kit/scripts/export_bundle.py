"""Bundle all report data (downsampled) into report/data/bundle.json."""
import json, os, re
import numpy as np

P = "/foss/designs/sky130_fc_opamp"
B = {}


def r4(a):
    return [float(f"{x:.5g}") for x in np.asarray(a).ravel()]


def wr(path):
    """ngspice wrdata: pairs of (x, y) columns."""
    d = np.loadtxt(path)
    return d[:, 0], d[:, 1::2]


for tag, d in (("pre", f"{P}/sim/pre"), ("post", f"{P}/sim/post"), ("post_c", f"{P}/sim/post_c"),
               ("baseline", f"{P}/sim/pre/baseline")):
    if not os.path.isdir(d):
        continue
    E = {}
    mf = f"{d}/metrics.json"
    if os.path.exists(mf):
        E["metrics"] = json.load(open(mf))
    if os.path.exists(f"{d}/ac.txt"):
        f, y = wr(f"{d}/ac.txt")
        E["ac"] = dict(f=r4(f), gdb=r4(y[:, 0]), ph=r4(y[:, 1]))
    for k in ("ad", "acm", "add", "ass"):
        p = f"{d}/rej_{k}.txt"
        if os.path.exists(p):
            f, y = wr(p)
            E[f"rej_{k}"] = dict(f=r4(f), g=r4(y[:, 0]))
    if os.path.exists(f"{d}/swing.txt"):
        x, y = wr(f"{d}/swing.txt")
        E["swing"] = dict(vd=r4(x[::4]), vo=r4(y[::4, 0]))
    if os.path.exists(f"{d}/icmr.txt"):
        x, y = wr(f"{d}/icmr.txt")
        E["icmr"] = dict(vi=r4(x[::3]), vo=r4(y[::3, 0]))
    for k in ("tran_small", "tran_large"):
        p = f"{d}/{k}.txt"
        if os.path.exists(p):
            t, y = wr(p)
            tt = np.concatenate([np.arange(15e-9, 140e-9, 0.25e-9), np.arange(415e-9, 540e-9, 0.25e-9)])
            E[k] = dict(t=r4(tt), vo=r4(np.interp(tt, t, y[:, 0])), vi=r4(np.interp(tt, t, y[:, 1])))
    if os.path.exists(f"{d}/noise.txt"):
        f, y = wr(f"{d}/noise.txt")
        E["noise"] = dict(f=r4(f), vn=r4(y[:, 0]))
    B[tag] = E

# device characterization (gm/Id)
C = {}
for dev in ("n", "p"):
    d = np.loadtxt(f"{P}/sim/char/char_{dev}.txt")
    vg = np.abs(d[:, 0]); data = d[:, 1::2].reshape(len(vg), 5, 5)
    curves = []
    for k, L in enumerate([0.15, 0.5, 1.0, 2.0, 4.0]):
        idd, gm, gds = (np.abs(data[:, k, i]) for i in range(3))
        ok = idd > 1e-9
        curves.append(dict(L=L, jd=r4(idd[ok][::3] / 4.0), gmid=r4(gm[ok][::3] / idd[ok][::3]),
                           av=r4(gm[ok][::3] / np.maximum(gds[ok][::3], 1e-15)), vth=float(np.median(np.abs(data[vg > 0.9, k, 3])))))
    C[dev] = curves
B["char"] = C
B["opt_sens"] = json.load(open(f"{P}/sim/pre/opt/sensitivity.json"))
B["opt_comb"] = json.load(open(f"{P}/sim/pre/opt/combined.json"))
B["design"] = json.load(open(f"{P}/report/data/design.json"))
B["layout"] = json.load(open(f"{P}/layout/build_info.json"))
B["lvs_tail"] = open(f"{P}/lvs/netgen.log").read()[-900:]
B["drc"] = open(f"{P}/layout/drc_report.txt").read()[-400:]
# parasitic C per net (C-only extraction)
tot = {}
for line in open(f"{P}/pex/fc_opamp_cx_sim.spice"):
    if line.startswith("C"):
        f = line.split()
        m = re.match(r"([0-9.eE+-]+)([fap]?)", f[3])
        val = float(m.group(1)) * {"f": 1e-15, "a": 1e-18, "p": 1e-12}.get(m.group(2), 1)
        for n in f[1:3]:
            tot[n] = tot.get(n, 0) + val
B["pex_c"] = {k: v for k, v in sorted(tot.items(), key=lambda x: -x[1])[:25]}
rc = open(f"{P}/pex/fc_opamp_rcx_sim.spice").read()
B["pex_counts"] = dict(devices=len(re.findall(r"^X", rc, flags=re.M)), caps=len(re.findall(r"^C", rc, flags=re.M)),
                       res=len(re.findall(r"^R", rc, flags=re.M)))
s = json.dumps(B, separators=(",", ":"))
open(f"{P}/report/data/bundle.json", "w").write(s)
print("bundle chars:", len(s))
