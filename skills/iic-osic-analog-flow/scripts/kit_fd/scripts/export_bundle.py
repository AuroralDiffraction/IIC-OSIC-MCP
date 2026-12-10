"""Bundle all report data (downsampled) into report/data/bundle.json (fully differential telescopic OTA)."""
import glob, json, os, re
import numpy as np

P = "/foss/designs/sky130_tele_ota"
CELL = "tele_ota"
B = {}


def r5(a):
    return [float(f"{x:.5g}") for x in np.asarray(a, dtype=float).ravel()]


def wr(path):
    """ngspice wrdata: pairs of (x, y) columns."""
    d = np.loadtxt(path)
    return d[:, 0], d[:, 1::2]


for tag in ("pre", "post", "post_c", "post_v1"):
    d = f"{P}/sim/{tag}"
    if not os.path.isdir(d):
        continue
    E = {}
    mf = f"{d}/metrics.json"
    if os.path.exists(mf):
        M = json.load(open(mf))
        if "mc" in M:      # keep the per-run values needed for histograms, drop the rest
            raw = M["mc"].pop("raw")
            M["mc"]["vos"] = r5([x["vos"] for x in raw])
            M["mc"]["cme"] = r5([x["cme"] for x in raw])
            M["mc"]["cmrr"] = r5([x["ad"] - x["acm"] for x in raw])
            M["mc"]["psrrp"] = r5([x["ad"] - x["add"] for x in raw])
            M["mc"]["psrrn"] = r5([x["ad"] - x["ass"] for x in raw])
        E["metrics"] = M
    if os.path.exists(f"{d}/ac.txt"):
        f, y = wr(f"{d}/ac.txt")
        E["ac"] = dict(f=r5(f), gdb=r5(y[:, 0]), ph=r5(y[:, 1]))
    if os.path.exists(f"{d}/cm_ac.txt"):
        f, y = wr(f"{d}/cm_ac.txt")
        E["cm_ac"] = dict(f=r5(f[::2]), cdb=r5(y[::2, 0]), cph=r5(y[::2, 1]))
    if os.path.exists(f"{d}/cm_step.txt"):
        t, y = wr(f"{d}/cm_step.txt")
        tt = np.arange(10e-9, 200e-9, 0.5e-9)
        E["cm_step"] = dict(t=r5(tt), vc=r5(np.interp(tt, t, (y[:, 0] + y[:, 1]) / 2)))
    for k in ("ad", "acm", "add", "ass"):
        p = f"{d}/rej_{k}.txt"
        if os.path.exists(p):
            f, y = wr(p)
            E[f"rej_{k}"] = dict(f=r5(f), dm=r5(y[:, 0]), cm=r5(y[:, 1]) if y.shape[1] > 1 else None)
    if os.path.exists(f"{d}/swing_gain.txt"):
        s = np.loadtxt(f"{d}/swing_gain.txt")
        E["swing"] = dict(vod=r5(s[:, 0]), vop=r5(s[:, 1]), von=r5(s[:, 2]), g=r5(s[:, 3]))
    if os.path.exists(f"{d}/icmr.txt"):
        s = np.loadtxt(f"{d}/icmr.txt")
        E["icmr"] = dict(vicm=r5(s[:, 0]), a0=r5(s[:, 1]), cme=r5(s[:, 2]))
    for k in ("tran_small", "tran_large"):
        p = f"{d}/{k}_vod.txt"
        if os.path.exists(p):
            s = np.loadtxt(p)
            tt = np.concatenate([np.arange(15e-9, 140e-9, 0.25e-9), np.arange(415e-9, 540e-9, 0.25e-9)])
            E[k] = dict(t=r5(tt), vod=r5(np.interp(tt, s[:, 0], s[:, 1])), vc=r5(np.interp(tt, s[:, 0], s[:, 2])))
    if os.path.exists(f"{d}/noise.txt"):
        f, y = wr(f"{d}/noise.txt")
        E["noise"] = dict(f=r5(f), vn=r5(y[:, 0]))
    B[tag] = E

# device characterization (gm/Id), same format as char.py output
C = {}
for dev in ("n", "p"):
    fn = f"{P}/sim/char/char_{dev}.txt"
    if not os.path.exists(fn):
        continue
    d = np.loadtxt(fn)
    vg = np.abs(d[:, 0]); data = d[:, 1::2].reshape(len(vg), 5, 5)
    curves = []
    for k, L in enumerate([0.15, 0.5, 1.0, 2.0, 4.0]):
        idd, gm, gds = (np.abs(data[:, k, i]) for i in range(3))
        ok = idd > 1e-9
        curves.append(dict(L=L, jd=r5(idd[ok][::3] / 4.0), gmid=r5(gm[ok][::3] / idd[ok][::3]),
                           av=r5(gm[ok][::3] / np.maximum(gds[ok][::3], 1e-15)),
                           vth=float(np.median(np.abs(data[vg > 0.9, k, 3])))))
    C[dev] = curves
B["char"] = C
for k, fn in (("opt_sens", "sim/pre/opt/sensitivity.json"), ("opt_comb", "sim/pre/opt/combined.json"),
              ("design", "report/data/design.json"), ("layout", "layout/build_info.json"),
              ("layout_v1", "pex/v1/build_info.json"), ("iterations", "report/data/iterations.json"),
              ("diag", "report/data/diag.json")):
    if os.path.exists(f"{P}/{fn}"):
        B[k] = json.load(open(f"{P}/{fn}"))
B["lvs_tail"] = open(f"{P}/lvs/netgen.log").read()[-900:]
B["lvs_counts"] = re.findall(r"Number of (devices|nets): (\d+)", open(f"{P}/lvs/lvs_report.txt").read())[-4:]
B["drc"] = open(f"{P}/layout/drc_report.txt").read()[-400:]
# parasitic C per net (C-only extraction)
tot = {}
for line in open(f"{P}/pex/{CELL}_cx_sim.spice"):
    if line.startswith("C"):
        f = line.split()
        m = re.match(r"([0-9.eE+-]+)([fap]?)", f[3])
        val = float(m.group(1)) * {"f": 1e-15, "a": 1e-18, "p": 1e-12}.get(m.group(2), 1)
        for n in f[1:3]:
            tot[n] = tot.get(n, 0) + val
B["pex_c"] = {k: v for k, v in sorted(tot.items(), key=lambda x: -x[1])[:30]}
rc = open(f"{P}/pex/{CELL}_rcx_sim.spice").read()
B["pex_counts"] = dict(devices=len(re.findall(r"^X", rc, flags=re.M)), caps=len(re.findall(r"^C", rc, flags=re.M)),
                       res=len(re.findall(r"^R", rc, flags=re.M)))
s = json.dumps(B, separators=(",", ":"))
open(f"{P}/report/data/bundle.json", "w").write(s)
print("bundle chars:", len(s))
