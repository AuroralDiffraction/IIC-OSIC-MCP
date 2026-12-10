#!/usr/bin/env python3
"""gm/Id characterization of sky130 nfet_01v8 / pfet_01v8 (tt, 27 C).
Writes sim/char/char_<dev>.npz and a summary table + plots."""
import os, subprocess, numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

PROJ = os.environ.get("PROJ", "/foss/designs/sky130_fc_opamp")
LIB = "/foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice"
D = f"{PROJ}/sim/char"
LS = [0.15, 0.5, 1.0, 2.0, 4.0]
W = 4.0
PARS = ["id", "gm", "gds", "vth", "cgg"]


def run(dev, vds=0.6):
    mod = f"sky130_fd_pr__{dev}fet_01v8"
    lines = [f"* {dev}fet char", f".lib {LIB} tt", ".param temp=27"]
    saves = []
    if dev == "n":
        lines += ["Vg g 0 0", f"Vd d 0 {vds}"]
        for k, L in enumerate(LS):
            lines.append(f"X{k} d g 0 0 {mod} L={L} W={W} nf=1")
    else:
        lines += ["Vg g 0 0", f"Vd d 0 {-vds}", "Vs s 0 0"]
        # source/bulk at 0, gate & drain negative -> VSG = -V(g)
        for k, L in enumerate(LS):
            lines.append(f"X{k} d g s s {mod} L={L} W={W} nf=1")
    for k in range(len(LS)):
        for p in PARS:
            saves.append(f"@m.x{k}.m{mod}[{p}]")
    lines.append(".save " + " ".join(saves))
    sweep = "dc Vg 0 1.8 0.005" if dev == "n" else "dc Vg 0 -1.8 -0.005"
    lines += [".control", sweep, "wrdata char_%s.txt " % dev + " ".join(saves), ".endc", ".end"]
    fn = f"{D}/char_{dev}.spice"
    open(fn, "w").write("\n".join(lines) + "\n")
    subprocess.run(["ngspice", "-b", fn], cwd=D, capture_output=True)
    raw = np.loadtxt(f"{D}/char_{dev}.txt")
    vg = np.abs(raw[:, 0])
    data = raw[:, 1::2].reshape(len(vg), len(LS), len(PARS))
    return vg, data


summary = []
fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
for dev, ls in (("n", "-"), ("p", "--")):
    vg, d = run(dev)
    for k, L in enumerate(LS):
        idd, gm, gds, vth, cgg = [np.abs(d[:, k, i]) for i in range(5)]
        ok = idd > 1e-9
        gmid = gm[ok] / idd[ok]
        jd = idd[ok] / W
        av = gm[ok] / np.maximum(gds[ok], 1e-15)
        ft = gm[ok] / (2 * np.pi * np.maximum(cgg[ok], 1e-18))
        ax[0].semilogx(jd, gmid, ls, label=f"{dev} L={L}")
        ax[1].plot(gmid, av, ls, label=f"{dev} L={L}")
        ax[2].plot(gmid, ft / 1e9, ls, label=f"{dev} L={L}")
        # values at gm/Id = 10 and 15
        row = [dev, L, float(np.median(vth[(vg > 0.9)]))]
        for t in (8, 12, 16):
            i = np.argmin(np.abs(gmid - t) + (np.arange(len(gmid)) < np.argmax(gmid)) * 1e3)
            row += [jd[i] * 1e6, av[i], ft[i] / 1e9]
        summary.append(row)
ax[0].set_xlabel("Id/W (A/um)"); ax[0].set_ylabel("gm/Id (1/V)")
ax[1].set_xlabel("gm/Id (1/V)"); ax[1].set_ylabel("gm/gds"); ax[1].set_yscale("log")
ax[2].set_xlabel("gm/Id (1/V)"); ax[2].set_ylabel("fT (GHz)"); ax[2].set_yscale("log")
for a in ax:
    a.grid(True, which="both", alpha=.3)
ax[1].legend(fontsize=6, ncol=2)
plt.tight_layout(); plt.savefig(f"{D}/gmid.png", dpi=130)

hdr = "dev   L    Vth  | gm/Id=8: Jd(uA/um) Av fT(GHz) | gm/Id=12: Jd Av fT | gm/Id=16: Jd Av fT"
print(hdr)
for r in summary:
    print(f"{r[0]}  {r[1]:4.2f} {r[2]:5.3f} | " + " | ".join(
        f"{r[3+3*j]:7.3f} {r[4+3*j]:6.1f} {r[5+3*j]:6.2f}" for j in range(3)))
np.save(f"{D}/summary.npy", np.array(summary, dtype=object), allow_pickle=True)
