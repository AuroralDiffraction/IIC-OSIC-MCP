#!/usr/bin/env python3
"""IEEE-style figures from data/bundle.json -> figs/*.pdf (Times, 8 pt, 3.45 in column)."""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
b = json.load(open(os.path.join(HERE, "data", "bundle.json")))
os.makedirs(os.path.join(HERE, "figs"), exist_ok=True)
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
                     "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7,
                     "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.spines.top": False,
                     "axes.spines.right": False, "pdf.fonttype": 42})
C1, C2, C3, C4 = "#1f4e79", "#c55a11", "#548235", "#7f7f7f"
W = 3.45

# ---------------- per-corner slack ----------------
order = ["min_ff_n40C_1v95", "nom_ff_n40C_1v95", "max_ff_n40C_1v95",
         "min_tt_025C_1v80", "nom_tt_025C_1v80", "max_tt_025C_1v80",
         "min_ss_100C_1v60", "nom_ss_100C_1v60", "max_ss_100C_1v60"]
cs = b["corners"]
lab = [c.replace("_n40C", "\n−40°C").replace("_025C", "\n25°C").replace("_100C", "\n100°C")
        .replace("_1v95", "\n1.95V").replace("_1v80", "\n1.80V").replace("_1v60", "\n1.60V") for c in order]
fig, axs = plt.subplots(2, 1, figsize=(W, 3.3), sharex=True)
x = range(len(order))
axs[0].bar([i - 0.2 for i in x], [cs[c]["setup_ws"] for c in order], 0.4, color=C1, label="worst (incl. I/O)")
axs[0].bar([i + 0.2 for i in x], [cs[c]["setup_r2r"] for c in order], 0.4, color="#9dc3e6", label="reg-to-reg")
axs[0].set_ylabel("setup slack (ns)")
axs[0].legend(frameon=False, ncol=2, loc="upper center", bbox_to_anchor=(0.5, 1.18))
axs[0].axhline(0, color="k", lw=0.6)
axs[1].bar(x, [cs[c]["hold_ws"] for c in order], 0.55, color=C2)
axs[1].set_ylabel("hold slack (ns)")
axs[1].axhline(0, color="k", lw=0.6)
axs[1].set_xticks(list(x)); axs[1].set_xticklabels(lab, fontsize=5.6)
for ax in axs:
    ax.grid(axis="y", lw=0.3, alpha=0.6)
fig.tight_layout(h_pad=0.6)
fig.savefig(os.path.join(HERE, "figs", "corners.pdf"))

# ---------------- iteration history ----------------
h = b["history"]
fig, ax = plt.subplots(figsize=(W, 2.2))
xs = list(range(1, len(h) + 1))
ax.bar(xs, [r["setup_ws"] for r in h], 0.55, color=[C2 if r["setup_ws"] < 0 else C1 for r in h])
ax.axhline(0, color="k", lw=0.6)
ax.set_ylabel("worst setup slack (ns)")
ax.set_xlabel("flow run")
ax.set_xticks(xs)
ax2 = ax.twinx()
ax2.plot(xs, [max(r["slew_vio"], 0.8) for r in h], "o-", color=C3, ms=3, lw=1, label="max-slew violations")
ax2.plot(xs, [max(r["diodes"], 0.8) for r in h], "s--", color=C4, ms=3, lw=1, label="antenna diodes")
ax2.set_yscale("log"); ax2.set_ylim(0.6, 2000)
ax2.set_ylabel("count (log)")
ax2.spines["right"].set_visible(True)
h1, l1 = ax2.get_legend_handles_labels()
fig.legend(h1, l1, frameon=False, loc="upper center", ncol=2, fontsize=6.5, bbox_to_anchor=(0.5, 1.0))
fig.tight_layout(rect=(0, 0, 1, 0.9))
fig.savefig(os.path.join(HERE, "figs", "iterations.pdf"))

# ---------------- receiver tolerance ----------------
tol = {int(k): v for k, v in b["sim_rtl"]["tolerance"].items()}
gl = {int(k): v for k, v in (b["sim_gls"] or {}).get("tolerance", {}).items()}
ks = sorted(tol)
fig, ax = plt.subplots(figsize=(W, 1.7))
ax.bar([k - 0.18 for k in ks], [tol[k] for k in ks], 0.36, color=C1, label="RTL")
if gl:
    ax.bar([k + 0.18 for k in ks], [gl.get(k, 0) for k in ks], 0.36, color="#9dc3e6", label="gate level")
ax.set_xlabel("sender bit-time error (%)  (+ = sender slower)")
ax.set_ylabel("frames received\nintact (of 8)")
ax.set_xticks(ks); ax.set_ylim(0, 9.5)
ax.legend(frameon=False, ncol=2, loc="upper center", bbox_to_anchor=(0.5, 1.22))
fig.tight_layout()
fig.savefig(os.path.join(HERE, "figs", "tolerance.pdf"))

# ---------------- power breakdown ----------------
p = b["power_tt"]
grp = ["Sequential", "Clock", "Combinational"]
fig, ax = plt.subplots(figsize=(W, 1.35))
left = 0
for g, col in zip(grp, [C1, C2, C3]):
    v = p[g]["total"] * 1e3
    ax.barh([0], [v], left=left, color=col, height=0.5)
    ax.text(left + v / 2, 0, f"{g}\n{v:.2f} mW", ha="center", va="center", color="white", fontsize=6.5)
    left += v
ax.set_yticks([]); ax.set_xlabel("power at nom_tt_025C_1v80, 100 MHz (mW)")
ax.set_xlim(0, left * 1.02)
ax.spines["left"].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(HERE, "figs", "power.pdf"))
print("figures written to", os.path.join(HERE, "figs"))
