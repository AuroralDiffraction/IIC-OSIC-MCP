#!/usr/bin/env python3
"""Report figures (IEEE column width) from data/bundle.json."""
import json
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

B = json.load(open("data/bundle.json"))
plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8, "legend.fontsize": 6.5,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.linewidth": 0.6, "lines.linewidth": 1.0,
    "grid.linewidth": 0.3, "grid.alpha": 0.5, "savefig.dpi": 300, "figure.dpi": 150,
})
W1 = 3.45   # single column width (in)
C = {"pre": "#1f4e9c", "post": "#c0392b", "base": "#7f7f7f", "post_c": "#2e8b57"}
LBL = {"pre": "Schematic", "post": "Post-layout (RC)", "base": "Baseline", "post_c": "Post-layout (C)"}


def arr(d, k):
    return np.asarray(d[k], dtype=float)


def save(fig, name):
    fig.savefig(f"figs/{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


# ---------------------------------------------------------------- gm/Id characterization
fig, ax = plt.subplots(1, 2, figsize=(W1 * 2 * 0.98, 2.0))
sty = {0.5: "-", 1.0: "--", 2.0: ":"}
for dev, col in (("n", "#1f4e9c"), ("p", "#c0392b")):
    for c in B["char"][dev]:
        if c["L"] not in sty:
            continue
        jd, gmid, av = arr(c, "jd"), arr(c, "gmid"), arr(c, "av")
        k = np.argmax(gmid)
        lab = f"{'nfet' if dev == 'n' else 'pfet'}, L={c['L']:g} µm"
        ax[0].semilogx(jd * 1e6, gmid, sty[c["L"]], color=col, label=lab)
        m = np.arange(len(gmid)) > k
        ax[1].semilogy(gmid[m], av[m], sty[c["L"]], color=col, label=lab)
ax[0].set_xlabel(r"$I_D/W$ (µA/µm)"); ax[0].set_ylabel(r"$g_m/I_D$ (V$^{-1}$)")
ax[0].set_xlim(1e-3, 300); ax[0].set_ylim(0, 30)
ax[1].set_xlabel(r"$g_m/I_D$ (V$^{-1}$)"); ax[1].set_ylabel(r"Intrinsic gain $g_m/g_{ds}$")
ax[1].set_xlim(4, 25); ax[1].set_ylim(5, 3000)
for a in ax:
    a.grid(True, which="both")
ax[0].legend(ncol=1, loc="lower left", frameon=False, fontsize=5.8)
ax[0].set_title("(a)", fontsize=8); ax[1].set_title("(b)", fontsize=8)
fig.tight_layout(w_pad=1.5)
save(fig, "gmid")

# ---------------------------------------------------------------- optimization
sens = B["opt_sens"]
groups = {"Lin": "Input pair M1,2", "Lps": "PMOS sources M3,4", "Lpc": "PMOS cascodes M5,6",
          "Lnc": "NMOS cascodes M7,8", "Lnm": "NMOS mirror M9,10", "Lnb": "Tail / bias (M0, MB)"}
base_L = {"Lin": 0.5, "Lps": 1.0, "Lpc": 0.5, "Lnc": 0.5, "Lnm": 1.0, "Lnb": 1.0}
fig, ax = plt.subplots(1, 2, figsize=(W1 * 2 * 0.98, 2.05))
mk = dict(zip(groups, "osD^vx"))
for g, name in groups.items():
    pts = sorted([(list(r["Ls"].values())[0], r["A0"], r["PM"]) for r in sens if list(r["Ls"])[0] == g])
    x = np.array([p[0] for p in pts]) / base_L[g]
    ax[0].plot(x, [p[1] for p in pts], marker=mk[g], ms=3, label=name)
ax[0].axhline(68.07, color="0.4", lw=0.6, ls=":")
ax[0].set_xscale("log", base=2); ax[0].set_xticks([0.5, 1, 2, 3]); ax[0].set_xticklabels(["0.5×", "1×", "2×", "3×"])
ax[0].set_xlabel("Channel length relative to baseline (W scaled with L)"); ax[0].set_ylabel(r"$A_0$ (dB)")
ax[0].legend(frameon=False, ncol=2, loc="upper left"); ax[0].grid(True, which="both"); ax[0].set_ylim(64, 77.5)
comb = [r for r in B["opt_comb"] if r["A0"]]
ok = np.array([r["PM"] >= 70 and r["GBW"] >= 40e6 for r in comb])
area = np.array([r["area"] for r in comb]); a0 = np.array([r["A0"] for r in comb])
ax[1].scatter(area[~ok], a0[~ok], s=6, c="0.75", marker="x", lw=0.6, label="PM < 70° or GBW < 40 MHz")
sc = ax[1].scatter(area[ok], a0[ok], s=8, c=[r["PM"] for r, o in zip(comb, ok) if o], cmap="viridis", label="feasible")
ax[1].scatter([322.5], [68.07], s=40, facecolors="none", edgecolors="k", lw=0.8)
ax[1].annotate("baseline", (322.5, 68.07), xytext=(560, 67.0), fontsize=6.5, arrowprops=dict(arrowstyle="-", lw=0.5))
ax[1].set_ylim(66.3, 78.6)
sel = [r for r in comb if r["Ls"] == {"Lin": 1.0, "Lps": 1.5, "Lpc": 1.0, "Lnc": 1.0, "Lnm": 1.0, "Lnb": 1.0}][0]
ax[1].scatter([sel["area"]], [sel["A0"]], s=60, marker="*", c="#c0392b", zorder=5)
ax[1].annotate("selected", (sel["area"], sel["A0"]), xytext=(1150, 73.6), fontsize=6.5, arrowprops=dict(arrowstyle="-", lw=0.5))
cb = fig.colorbar(sc, ax=ax[1], pad=0.01); cb.set_label("PM (°)", fontsize=7); cb.ax.tick_params(labelsize=6)
ax[1].set_xlabel(r"Total gate area $\Sigma WL$ (µm$^2$)"); ax[1].set_ylabel(r"$A_0$ (dB)")
ax[1].grid(True)
ax[0].set_title("(a) one group at a time", fontsize=8); ax[1].set_title("(b) combined search (192 points)", fontsize=8)
fig.tight_layout(w_pad=1.2)
save(fig, "optimization")

# ---------------------------------------------------------------- Bode
fig, ax = plt.subplots(2, 1, figsize=(W1, 2.9), sharex=True, gridspec_kw=dict(height_ratios=[1.3, 1]))
for tag, key in (("base", "baseline"), ("pre", "pre"), ("post", "post")):
    d = B[key]["ac"]
    f, g, ph = arr(d, "f"), arr(d, "gdb"), arr(d, "ph")
    ls = ":" if tag == "base" else ("-" if tag == "pre" else "--")
    ax[0].semilogx(f, g, ls, color=C[tag], label=LBL[tag] if tag != "base" else "Baseline (before optimization)")
    ax[1].semilogx(f, ph, ls, color=C[tag])
ax[0].axhline(0, color="k", lw=0.4)
ax[0].set_ylabel("Gain (dB)"); ax[1].set_ylabel("Phase (°)"); ax[1].set_xlabel("Frequency (Hz)")
ax[0].set_ylim(-48, 85); ax[1].set_ylim(-200, 10); ax[1].set_yticks([-180, -135, -90, -45, 0])
ax[1].axhline(-180, color="k", lw=0.4)
for a in ax:
    a.grid(True, which="both"); a.set_xlim(1, 1e10)
ax[0].legend(frameon=False, loc="lower left", fontsize=6)
pre, post = B["pre"]["metrics"]["ac"], B["post"]["metrics"]["ac"]
ax[0].text(1.6, 40, f"Schematic: $A_0$={pre['A0']:.1f} dB, GBW={pre['GBW']/1e6:.1f} MHz, PM={pre['PM']:.1f}°\n"
           f"Post-layout: $A_0$={post['A0']:.1f} dB, GBW={post['GBW']/1e6:.1f} MHz, PM={post['PM']:.1f}°",
           fontsize=5.8, ha="left", va="center")
fig.tight_layout(h_pad=0.3)
save(fig, "bode")

# ---------------------------------------------------------------- CMRR / PSRR
fig, ax = plt.subplots(figsize=(W1, 2.0))
for tag, ls in (("pre", "-"), ("post", "--")):
    d = B[tag]
    f = arr(d["rej_ad"], "f"); ad = arr(d["rej_ad"], "g")
    ax.semilogx(f, ad - arr(d["rej_acm"], "g"), ls, color="#1f4e9c", label=f"CMRR, {LBL[tag].lower()}")
    ax.semilogx(f, ad - arr(d["rej_add"], "g"), ls, color="#c0392b", label=f"PSRR+, {LBL[tag].lower()}")
    ax.semilogx(f, ad - arr(d["rej_ass"], "g"), ls, color="#2e8b57", label=f"PSRR−, {LBL[tag].lower()}")
ax.set_xlabel("Frequency (Hz)"); ax.set_ylabel("Rejection (dB)"); ax.grid(True, which="both")
ax.set_xlim(1, 1e9); ax.set_ylim(0, 110)
ax.legend(frameon=False, ncol=2, fontsize=5.8, loc="lower left")
fig.tight_layout()
save(fig, "rejection")

# ---------------------------------------------------------------- DC: swing and buffer range
fig, ax = plt.subplots(1, 2, figsize=(W1 * 2 * 0.98, 1.95))
for tag, ls in (("pre", "-"), ("post", "--")):
    d = B[tag]["swing"]; vd, vo = arr(d, "vd"), arr(d, "vo")
    g = np.gradient(vo, vd)
    ax[0].semilogy(vo, np.maximum(g, 1), ls, color=C[tag], label=LBL[tag])
    d = B[tag]["icmr"]; vi, vo2 = arr(d, "vi"), arr(d, "vo")
    ax[1].plot(vi, (vo2 - vi) * 1e3, ls, color=C[tag], label=LBL[tag])
m = B["pre"]["metrics"]["swing"]
ax[0].axhline(1000, color="k", lw=0.5, ls=":"); ax[0].text(0.05, 1300, "60 dB", fontsize=6)
ax[0].axvspan(m["SWING60_LO"], m["SWING60_HI"], color="#1f4e9c", alpha=0.08)
ax[0].set_xlabel(r"$V_{OUT}$ (V)"); ax[0].set_ylabel(r"Open-loop gain $dV_{OUT}/dV_{ID}$ (V/V)")
ax[0].set_xlim(0, 1.8); ax[0].set_ylim(10, 2e4); ax[0].grid(True, which="both"); ax[0].legend(frameon=False, loc="lower center")
ax[1].set_xlabel(r"$V_{IN}$ (V)"); ax[1].set_ylabel(r"Buffer error $V_{OUT}-V_{IN}$ (mV)")
ax[1].set_xlim(0, 1.8); ax[1].set_ylim(-20, 20); ax[1].grid(True)
mi = B["pre"]["metrics"]["icmr"]
ax[1].axvspan(mi["ICMR_LO"], mi["ICMR_HI"], color="#1f4e9c", alpha=0.08)
ax[0].set_title("(a) output swing", fontsize=8); ax[1].set_title("(b) unity-gain buffer input range", fontsize=8)
fig.tight_layout(w_pad=1.5)
save(fig, "dc")

# ---------------------------------------------------------------- transient
fig, ax = plt.subplots(1, 2, figsize=(W1 * 2 * 0.98, 1.95))
for k, (key, a) in enumerate((("tran_small", ax[0]), ("tran_large", ax[1]))):
    for tag, ls in (("pre", "-"), ("post", "--")):
        d = B[tag][key]; t, vo, vi = arr(d, "t"), arr(d, "vo"), arr(d, "vi")
        m = t < 200e-9
        if tag == "pre":
            a.plot(t[m] * 1e9, vi[m], color="0.55", lw=0.7, label="Input")
        a.plot(t[m] * 1e9, vo[m], ls, color=C[tag], label=LBL[tag])
    a.set_xlabel("Time (ns)"); a.set_ylabel("Voltage (V)"); a.grid(True); a.set_xlim(15, 120)
    a.legend(frameon=False, loc="lower right")
tr = B["pre"]["metrics"]["tran"]; trp = B["post"]["metrics"]["tran"]
ax[0].set_title(f"(a) 100-mV step: $t_{{s,0.1\\%}}$ = {tr['TS01_rise']*1e9:.1f} ns (sch.), {trp['TS01_rise']*1e9:.1f} ns (post)", fontsize=7)
ax[1].set_title(f"(b) 0.5-V step: SR = +{tr['SR_rise']:.1f}/−{tr['SR_fall']:.1f} V/µs (sch.)", fontsize=7)
fig.tight_layout(w_pad=1.5)
save(fig, "tran")

# ---------------------------------------------------------------- noise
fig, ax = plt.subplots(figsize=(W1, 1.9))
for tag, ls in (("pre", "-"), ("post", "--")):
    d = B[tag]["noise"]; f, vn = arr(d, "f"), arr(d, "vn")
    ax.loglog(f, vn * 1e9, ls, color=C[tag], label=LBL[tag])
ax.set_xlabel("Frequency (Hz)"); ax.set_ylabel(r"Input noise (nV/$\sqrt{\rm Hz}$)")
ax.grid(True, which="both"); ax.set_xlim(1, 1e8); ax.legend(frameon=False)
fig.tight_layout()
save(fig, "noise")

# ---------------------------------------------------------------- PVT + Monte Carlo
fig, ax = plt.subplots(1, 2, figsize=(W1 * 2 * 0.98, 2.0))
mark = {"tt": "o", "ss": "v", "ff": "^", "sf": "s", "fs": "D"}
for tag in ("pre", "post"):
    for c in B[tag]["metrics"]["corners"]:
        ax[0].scatter(c["GBW"] / 1e6, c["A0"], s=10, marker=mark[c["corner"]],
                      facecolors=C[tag] if tag == "pre" else "none", edgecolors=C[tag], lw=0.6)
for k, m in mark.items():
    ax[0].scatter([], [], marker=m, c="k", s=10, label=k)
ax[0].scatter([], [], marker="o", c=C["pre"], s=10, label="schematic (filled)")
ax[0].scatter([], [], marker="o", facecolors="none", edgecolors=C["post"], s=10, label="post-layout (open)")
ax[0].set_xlabel("GBW (MHz)"); ax[0].set_ylabel(r"$A_0$ (dB)"); ax[0].grid(True)
ax[0].legend(frameon=False, fontsize=5.5, ncol=2, loc="lower right")
bins = np.linspace(-8, 8, 33)
for tag in ("pre", "post"):
    v = np.array(B[tag]["metrics"]["mc"]["VOS"]) * 1e3
    ax[1].hist(v, bins=bins, histtype="stepfilled" if tag == "pre" else "step", alpha=0.35 if tag == "pre" else 1,
               color=C[tag], lw=1.0, label=f"{LBL[tag]}: μ={v.mean():.2f} mV, σ={v.std(ddof=1):.2f} mV")
ax[1].set_xlabel(r"Input offset $V_{OS}$ (mV)"); ax[1].set_ylabel("Count (of 200)"); ax[1].grid(True)
ax[1].legend(frameon=False, fontsize=5.8, loc="upper left")
ax[0].set_title("(a) 45 PVT corners (5 process × 3 T × 3 VDD)", fontsize=7.5)
ax[1].set_title("(b) Monte Carlo mismatch, tt, 27 °C", fontsize=7.5)
fig.tight_layout(w_pad=1.5)
save(fig, "pvt_mc")

# noise numbers for the text
for tag in ("pre", "post"):
    d = B[tag]["noise"]; f, vn = arr(d, "f"), arr(d, "vn")
    band = (f >= 1e4) & (f <= 1e7)
    w = vn[band].min()
    n1k = np.interp(3, np.log10(f), vn)
    fc = 1e3 * ((n1k / w) ** 2 - 1)
    print(tag, f"white={w*1e9:.1f} nV/rtHz  1k={n1k*1e9:.0f}  1/f corner~{fc/1e3:.0f} kHz")
print("figures done")
