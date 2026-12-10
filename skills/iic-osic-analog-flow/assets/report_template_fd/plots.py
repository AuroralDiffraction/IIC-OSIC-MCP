#!/usr/bin/env python3
"""Report figures (IEEE column width) for the fully differential telescopic OTA, from data/bundle.json."""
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
W1 = 3.45
W2 = W1 * 2 * 0.98
C = {"pre": "#1f4e9c", "post": "#c0392b", "post_c": "#2e8b57", "post_v1": "#e69f00"}
LBL = {"pre": "Schematic", "post": "Post-layout (RC)", "post_c": "Post-layout (C only)", "post_v1": "Layout v1 (RC)"}
LS = {"pre": "-", "post": "--", "post_c": "-.", "post_v1": ":"}
DES = B["design"]


def arr(d, k):
    return np.asarray(d[k], dtype=float)


def save(fig, name):
    fig.savefig(f"figs/{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


# ---------------------------------------------------------------- gm/Id characterization
fig, ax = plt.subplots(2, 1, figsize=(W1, 3.6))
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
fig.tight_layout(h_pad=0.8)
save(fig, "gmid")

# ---------------------------------------------------------------- optimization
sens = B["opt_sens"]
groups = {"Lin": r"Input pair $M_{1,2}$", "Lnc": r"NMOS cascodes $M_{3,4}$", "Lpc": r"PMOS cascodes $M_{5,6}$",
          "Lps": r"PMOS sources $M_{7,8}$", "Lnb": r"Tail / bias", "Lcm": r"CMFB pairs"}
base_L = {"Lin": 1.0, "Lnc": 1.0, "Lpc": 0.5, "Lps": 1.0, "Lnb": 1.0, "Lcm": 2.0}
fig, ax = plt.subplots(1, 2, figsize=(W2, 2.1))
mk = dict(zip(groups, "osD^vx"))
ref = [r for r in sens if list(r["Ls"]) == ["Lin"] and abs(r["Ls"]["Lin"] - 1.0) < 1e-6][0]
for g, name in groups.items():
    pts = sorted([(list(r["Ls"].values())[0], r["A0"], r["CMPM"]) for r in sens if list(r["Ls"])[0] == g])
    x = np.array([p[0] for p in pts]) / base_L[g]
    ax[0].plot(x, [p[1] for p in pts], marker=mk[g], ms=3, label=name)
ax[0].axhline(ref["A0"], color="0.4", lw=0.6, ls=":")
ax[0].set_xscale("log", base=2); ax[0].set_xticks([0.5, 1, 2, 3]); ax[0].set_xticklabels(["0.5×", "1×", "2×", "3×"])
ax[0].set_xlabel("Channel length relative to reference (W scaled with L)"); ax[0].set_ylabel(r"$A_0$ (dB)")
ax[0].legend(frameon=False, ncol=2, loc="upper left", fontsize=5.8); ax[0].grid(True, which="both")
ax[0].set_ylim(74.5, 84)
comb = [r for r in B["opt_comb"] if r["A0"]]
ok = np.array([r["PMmin"] >= 65 and r["GBWmin"] >= 60e6 and (r["CMPM"] or 0) >= 60 for r in comb])
a0 = np.array([r["A0"] for r in comb]); a0m = np.array([r["A0min"] for r in comb])
cmpm = np.array([r["CMPM"] or 0 for r in comb])
ax[1].scatter(a0[~ok], a0m[~ok], s=7, c="0.7", marker="x", lw=0.6, label="fails PM, GBW or CMFB-PM limit")
sc = ax[1].scatter(a0[ok], a0m[ok], s=9, c=cmpm[ok], cmap="viridis", label="feasible")
sel = [r for r in comb if r["Ls"] == {"Lin": 1.0, "Lnc": 1.0, "Lpc": 1.0, "Lps": 1.0}][0]
ax[1].scatter([sel["A0"]], [sel["A0min"]], s=60, marker="*", c="#c0392b", zorder=5)
ax[1].annotate("knee (selected)", (sel["A0"], sel["A0min"]), xytext=(78.9, 73.55), fontsize=6.5,
               arrowprops=dict(arrowstyle="-", lw=0.5))
cb = fig.colorbar(sc, ax=ax[1], pad=0.01); cb.set_label("CMFB loop PM (°)", fontsize=7); cb.ax.tick_params(labelsize=6)
ax[1].set_xlabel(r"$A_0$ at tt, 27 °C (dB)"); ax[1].set_ylabel(r"Worst-corner $A_0$ (dB)")
ax[1].grid(True); ax[1].legend(frameon=False, loc="lower right", fontsize=5.8)
ax[0].set_title("(a) one group at a time", fontsize=8)
ax[1].set_title(f"(b) combined search ({len(comb)} points)", fontsize=8)
fig.tight_layout(w_pad=1.2)
save(fig, "optimization")

# ---------------------------------------------------------------- Bode (differential)
fig, ax = plt.subplots(2, 1, figsize=(W1, 2.9), sharex=True, gridspec_kw=dict(height_ratios=[1.3, 1]))
for tag in ("pre", "post"):
    d = B[tag]["ac"]
    f, g, ph = arr(d, "f"), arr(d, "gdb"), arr(d, "ph")
    ax[0].semilogx(f, g, LS[tag], color=C[tag], label=LBL[tag])
    ax[1].semilogx(f, ph, LS[tag], color=C[tag])
ax[0].axhline(0, color="k", lw=0.4)
ax[0].set_ylabel("Gain (dB)"); ax[1].set_ylabel("Phase (°)"); ax[1].set_xlabel("Frequency (Hz)")
ax[0].set_ylim(-40, 92); ax[1].set_ylim(-200, 10); ax[1].set_yticks([-180, -135, -90, -45, 0])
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

# ---------------------------------------------------------------- CMFB loop
fig, ax = plt.subplots(1, 2, figsize=(W2, 2.0))
cv = DES["cmloop"]["curve"]
f, mag, ph = arr(cv, "f"), arr(cv, "mag"), arr(cv, "ph")
a2 = ax[0].twinx()
ax[0].semilogx(f, mag, color="#1f4e9c", label="|T|")
a2.semilogx(f, ph, "--", color="#c0392b", label="phase")
ax[0].axhline(0, color="k", lw=0.4)
ax[0].set_xlim(1, 1e10); ax[0].set_ylim(-60, 80); a2.set_ylim(-200, 20); a2.set_yticks([-180, -135, -90, -45, 0])
ax[0].set_xlabel("Frequency (Hz)"); ax[0].set_ylabel("CM loop gain |T| (dB)", color="#1f4e9c")
a2.set_ylabel("Phase (°)", color="#c0392b"); a2.tick_params(labelsize=7)
ax[0].grid(True, which="both")
cl = DES["cmloop"]
ax[0].text(2, -45, f"$T_0$={cl['T0']:.1f} dB, $f_u$={cl['UGB']/1e6:.2f} MHz, PM={cl['PM']:.1f}°", fontsize=6)
for tag in ("pre", "post"):
    d = B[tag].get("cm_step")
    if d:
        t, vc = arr(d, "t"), arr(d, "vc")
        ax[1].plot(t * 1e9, (vc - vc[0]) * 1e3, LS[tag], color=C[tag], label=LBL[tag])
ax[1].axhline(50, color="0.5", lw=0.5, ls=":")
ax[1].set_xlabel("Time (ns)"); ax[1].set_ylabel(r"$\Delta V_{OC}$ (mV)"); ax[1].grid(True)
ax[1].set_xlim(10, 200); ax[1].legend(frameon=False, loc="lower right")
ax[0].set_title("(a) CMFB loop gain (double injection at $V_{cmfb}$)", fontsize=7.5)
ax[1].set_title(r"(b) output CM response to a 50-mV $V_{OCM}$ step", fontsize=7.5)
fig.tight_layout(w_pad=1.5)
save(fig, "cmfb")

# ---------------------------------------------------------------- DC: swing and input CM range
fig, ax = plt.subplots(1, 2, figsize=(W2, 1.95))
for tag in ("pre", "post"):
    d = B[tag]["swing"]; vod, g = arr(d, "vod"), arr(d, "g")
    ax[0].semilogy(vod, np.maximum(g, 1), LS[tag], color=C[tag], label=LBL[tag])
    d = B[tag]["icmr"]
    ax[1].plot(arr(d, "vicm"), arr(d, "a0"), LS[tag], color=C[tag], label=LBL[tag])
m = B["pre"]["metrics"]["swing"]
ax[0].axhline(1000, color="k", lw=0.5, ls=":"); ax[0].text(-0.95, 1250, "60 dB", fontsize=6)
ax[0].axvspan(m["VOD_LO"], m["VOD_HI"], color="#1f4e9c", alpha=0.08)
ax[0].set_xlabel(r"Differential output $V_{OD}$ (V)"); ax[0].set_ylabel(r"Open-loop gain (V/V)")
ax[0].set_xlim(-1.0, 1.0); ax[0].set_ylim(10, 5e4); ax[0].grid(True, which="both")
ax[0].legend(frameon=False, loc="lower center")
mi = B["pre"]["metrics"]["icmr"]
ax[1].axvspan(mi["ICMR_LO"], mi["ICMR_HI"], color="#1f4e9c", alpha=0.08)
a3 = ax[1].twinx()
d = B["pre"]["icmr"]
a3.plot(arr(d, "vicm"), arr(d, "cme") * 1e3, color="0.45", lw=0.8, ls=":")
a3.set_ylim(-60, 60); a3.set_ylabel("Output CM error (mV, sch.)", fontsize=7, color="0.35"); a3.tick_params(labelsize=7)
ax[1].set_xlabel(r"Input common mode $V_{ICM}$ (V)"); ax[1].set_ylabel(r"$A_0$ (dB)")
ax[1].set_xlim(0.5, 1.4); ax[1].set_ylim(40, 90); ax[1].grid(True); ax[1].legend(frameon=False, loc="lower center")
ax[0].set_title("(a) output swing (gain vs. servoed $V_{OD}$)", fontsize=8)
ax[1].set_title("(b) input common-mode range", fontsize=8)
fig.tight_layout(w_pad=1.5)
save(fig, "dc")

# ---------------------------------------------------------------- transient
fig, ax = plt.subplots(1, 2, figsize=(W2, 1.95))
for key, a in (("tran_small", ax[0]), ("tran_large", ax[1])):
    for tag in ("pre", "post"):
        d = B[tag][key]; t, vod = arr(d, "t"), arr(d, "vod")
        m = t < 200e-9
        a.plot(t[m] * 1e9, vod[m], LS[tag], color=C[tag], label=LBL[tag])
    a.set_xlabel("Time (ns)"); a.set_ylabel(r"$V_{OD}$ (V)"); a.grid(True); a.set_xlim(15, 110)
    a.legend(frameon=False, loc="lower right")
d = B["pre"]["tran_large"]; t, vc = arr(d, "t"), arr(d, "vc"); m = t < 200e-9
base = np.mean(vc[(t > 15e-9) & (t < 19.5e-9)])          # CM disturbance relative to the pre-step value
a4 = ax[1].twinx(); a4.plot(t[m] * 1e9, (vc[m] - base) * 1e3, color="0.5", lw=0.7, ls=":")
a4.set_ylim(-25, 25); a4.set_ylabel("CM disturbance (mV)", fontsize=7, color="0.4"); a4.tick_params(labelsize=7)
tr = B["pre"]["metrics"]["tran"]; trp = B["post"]["metrics"]["tran"]
ax[0].set_title(f"(a) 100-mV step: $t_{{s,0.1\\%}}$ = {tr['TS01_fall']*1e9:.1f} ns (sch.), "
                f"{trp['TS01_fall']*1e9:.1f} ns (post)", fontsize=7)
ax[1].set_title(f"(b) 0.8-V step: SR = {tr['SRM_fall']:.1f} V/µs differential (sch.)", fontsize=7)
fig.tight_layout(w_pad=1.5)
save(fig, "tran")

# ---------------------------------------------------------------- noise
fig, ax = plt.subplots(figsize=(W1, 1.9))
for tag in ("pre", "post"):
    d = B[tag]["noise"]; f, vn = arr(d, "f"), arr(d, "vn")
    ax.loglog(f, vn * 1e9, LS[tag], color=C[tag], label=LBL[tag])
ax.set_xlabel("Frequency (Hz)"); ax.set_ylabel(r"Input noise (nV/$\sqrt{\rm Hz}$)")
ax.grid(True, which="both"); ax.set_xlim(1, 1e8); ax.legend(frameon=False)
fig.tight_layout()
save(fig, "noise")

# ---------------------------------------------------------------- PVT + Monte Carlo (one 2x2 figure)
fig, axs = plt.subplots(2, 2, figsize=(W2, 3.9))
ax = axs[0]
mark = {"tt": "o", "ss": "v", "ff": "^", "sf": "s", "fs": "D"}
for tag in ("pre", "post"):
    for c in B[tag]["metrics"]["corners"]:
        ax[0].scatter(c["GBW"] / 1e6, c["A0"], s=10, marker=mark[c["corner"]],
                      facecolors=C[tag] if tag == "pre" else "none", edgecolors=C[tag], lw=0.6)
for k, mm in mark.items():
    ax[0].scatter([], [], marker=mm, c="k", s=10, label=k)
ax[0].scatter([], [], marker="o", c=C["pre"], s=10, label="schematic (filled)")
ax[0].scatter([], [], marker="o", facecolors="none", edgecolors=C["post"], s=10, label="post-layout (open)")
ax[0].axvline(70, color="0.4", lw=0.6, ls=":"); ax[0].axhline(80, color="0.4", lw=0.6, ls=":")
ax[0].set_xlabel("GBW (MHz)"); ax[0].set_ylabel(r"$A_0$ (dB)"); ax[0].grid(True)
ax[0].legend(frameon=False, fontsize=5.3, ncol=2, loc="lower right")
cc = DES["cmloop"]["corners"]
temps = {-40: "#1f4e9c", 27: "#2e8b57", 125: "#c0392b"}
for i, c in enumerate(cc):
    ax[1].scatter(c["UGB"] / 1e6, c["PM"], s=10, marker=mark[c["corner"]], c=temps[c["temp"]])
for t, col in temps.items():
    ax[1].scatter([], [], s=10, c=col, label=f"{t} °C")
ax[1].set_xlabel("CMFB loop unity-gain frequency (MHz)"); ax[1].set_ylabel("CMFB loop PM (°)"); ax[1].grid(True)
ax[1].legend(frameon=False, fontsize=6, loc="lower left")
ax[0].set_title("(a) differential: 45 PVT corners", fontsize=7.5)
ax[1].set_title("(b) CMFB loop: 45 PVT corners (schematic)", fontsize=7.5)
ax = axs[1]
bins = np.linspace(-6, 6, 37)
for tag in ("pre", "post"):
    mc = B[tag]["metrics"].get("mc")
    if not mc:
        continue
    v = np.array(mc["vos"]) * 1e3
    ax[0].hist(v, bins=bins, histtype="stepfilled" if tag == "pre" else "step", alpha=0.35 if tag == "pre" else 1,
               color=C[tag], lw=1.0, label=f"{LBL[tag]}: μ={v.mean():.2f}, σ={v.std(ddof=1):.2f} mV")
    for key, col, nm in (("cmrr", "#1f4e9c", "CMRR"), ("psrrp", "#c0392b", "PSRR+")):
        x = np.sort(np.array(mc[key]))
        ax[1].plot(x, np.arange(1, len(x) + 1) / len(x), LS[tag], color=col, label=f"{nm}, {LBL[tag][0].lower() + LBL[tag][1:]}")
ax[0].set_xlabel(r"Input offset $V_{OS}$ (mV)"); ax[0].set_ylabel("Count (of 200)"); ax[0].grid(True)
ax[0].legend(frameon=False, fontsize=5.8, loc="upper left")
ax[1].set_xlabel("Rejection at 10 Hz (dB)"); ax[1].set_ylabel("Cumulative fraction"); ax[1].grid(True)
ax[1].legend(frameon=False, fontsize=5.6, loc="lower right"); ax[1].set_xlim(55, 140)
ax[0].set_title("(c) Monte Carlo offset, tt, 27 °C", fontsize=7.5)
ax[1].set_title("(d) mismatch-limited CMRR / PSRR+ (CDF)", fontsize=7.5)
fig.tight_layout(w_pad=1.5, h_pad=1.0)
save(fig, "pvt")

for tag in ("pre", "post"):
    d = B[tag]["noise"]; f, vn = arr(d, "f"), arr(d, "vn")
    band = (f >= 1e4) & (f <= 1e7)
    print(tag, f"white={vn[band].min()*1e9:.2f} nV/rtHz  1k={np.interp(3, np.log10(f), vn)*1e9:.0f}")
print("figures done")
