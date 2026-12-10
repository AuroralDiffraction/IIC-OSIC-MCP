#!/usr/bin/env python3
"""Fill main_template.tex from data/bundle.json -> main.tex. Every number in the report text comes
from here, so text and data cannot drift apart. Unfilled or unknown markers abort the build."""
import json, math, os, re, sys
import numpy as np

B = json.load(open("data/bundle.json"))
D = B["design"]
pre, post = B["pre"]["metrics"], B["post"]["metrics"]
V = {}


def f(x, n=1):
    """Plain number (siunitx-safe); wrap possibly negative values in \\num{} in the template."""
    return f"{x:.{n}f}"


def corner_stats(M):
    C = M["corners"]
    A = np.array([c["A0"] for c in C]); G = np.array([c["GBW"] for c in C]); P = np.array([c["PM"] for c in C])
    W = np.array([c["P"] for c in C]); E = np.array([abs(c["VOCM_ERR"]) for c in C])
    K = np.array([c["CM_PEAK"] - c["CM_DC"] for c in C])      # peaking above the DC tracking gain
    low = [c for c in C if c["GBW"] < 70e6]
    return dict(A0min=A.min(), A0max=A.max(), GBWmin=G.min() / 1e6, GBWmax=G.max() / 1e6, PMmin=P.min(),
                PMmax=P.max(), Pmin=W.min() * 1e6, Pmax=W.max() * 1e6, cme=E.max() * 1e3, cmpk=K.max(),
                n80=int((A >= 80).sum()), n80low=int((A < 80).sum()), nlow=len(low),
                low_temps=sorted({c["temp"] for c in low}))


# ---------------- layout
sx, sy = B["layout"]["size_um"]
V["area"] = rf"{sx:.1f}\times{sy:.1f}"
V["area_mm2"] = f"{sx * sy / 1e6:.4f}"
V["nets"] = str(len(B["layout"]["nets"]))
lc = dict()
for k, v in B["lvs_counts"]:
    lc.setdefault(k, []).append(int(v))
assert len(set(lc["devices"])) == 1 and len(set(lc["nets"])) == 1, lc
V["lvs_dev"], V["lvs_nets"] = str(lc["devices"][0]), str(lc["nets"][0])
V["pex_caps"], V["pex_res"] = str(B["pex_counts"]["caps"]), str(B["pex_counts"]["res"])
pc = B["pex_c"]
V["pexc_out"] = f(1e15 * (pc["outp"] + pc["outn"]) / 2, 0)
ynet = [k for k in pc if k.lower() in ("ya", "yb", "xm5.s1", "xm6.s1")]   # extracted names: PMOS cascode sources
V["pexc_y"] = f(1e15 * np.mean([pc[k] for k in ynet]), 0) if ynet else "n/a"

# ---------------- conditions
V["vicm"] = f(pre["VICM"], 1); V["vocm"] = f(pre["VOCM"], 1)

# ---------------- nominal metrics
for tag, M in (("pre", pre), ("post", post)):
    a, cm, tr, sw, ic, nz, rj = M["ac"], M["cm"], M["tran"], M["swing"], M["icmr"], M["noise"], M["rej"]
    V[f"{tag}_A0"] = f(a["A0"]); V[f"{tag}_GBW"] = f(a["GBW"] / 1e6); V[f"{tag}_PM"] = f(a["PM"])
    V[f"{tag}_P"] = f(a["P"] * 1e6, 0); V[f"{tag}_GM"] = f(a["GM"]); V[f"{tag}_cme"] = f(a["VOCM_ERR"] * 1e3)
    V[f"{tag}_cmts"] = f(cm["CM_STEP_TS1"] * 1e9); V[f"{tag}_cmbw"] = f(cm["CM_BW"] / 1e6)
    V[f"{tag}_cmgain"] = f(cm["CM_STEP_GAIN"], 2)
    V[f"{tag}_SR"] = f((tr["SRM_fall"] + tr["SRM_rise"]) / 2); V[f"{tag}_ts01"] = f(tr["TS01_fall"] * 1e9)
    tl = B[tag]["tran_large"]; tt_, vc_ = np.array(tl["t"]), np.array(tl["vc"])
    base = vc_[(tt_ > 15e-9) & (tt_ < 19.5e-9)].mean()          # relative to the pre-step CM
    V[f"{tag}_cmdist"] = f(1e3 * np.abs(vc_[(tt_ > 20e-9) & (tt_ < 140e-9)] - base).max())
    V[f"{tag}_vod"] = f(min(sw["VOD_HI"], -sw["VOD_LO"]), 2)
    V[f"{tag}_outp_lo"] = f(sw["OUTP_LO"], 2); V[f"{tag}_outp_hi"] = f(sw["OUTP_HI"], 2)
    V[f"{tag}_vod60_lo"] = f(sw["VOD60_LO"], 2); V[f"{tag}_vod60_hi"] = f(sw["VOD60_HI"], 2)
    V[f"{tag}_icmr_lo"] = f(ic["ICMR_LO"], 2); V[f"{tag}_icmr_hi"] = f(ic["ICMR_HI"], 2)
    V[f"{tag}_vnw"] = f(nz["VN_white"] * 1e9, 2); V[f"{tag}_vnint"] = f(nz["VN_int_1Hz_10MHz"] * 1e6)
    V[f"{tag}_vn1k"] = f(nz["VN_1k"] * 1e9, 0); V[f"{tag}_fc"] = f(nz["F_CORNER"] / 1e3, 0)
    V[f"{tag}_acmcm"] = f(-rj["Acm_cm_dB"]); V[f"{tag}_addcm"] = f(-rj["Add_cm_dB"])
    V[f"{tag}_cmrr_nom"] = f(rj["CMRR"]); V[f"{tag}_psp_nom"] = f(rj["PSRRp"]); V[f"{tag}_psn_nom"] = f(rj["PSRRn"])
    mc = M["mc"]
    t = "premc" if tag == "pre" else "postmc"
    V[f"{t}_vos_sd"] = f(mc["VOS"]["STD"] * 1e3, 2); V[f"{t}_cmrr_med"] = f(mc["CMRR"]["P50"])
    V[f"{t}_cmrr_p1"] = f(mc["CMRR"]["P1"]); V[f"{t}_psp_med"] = f(mc["PSRRp"]["P50"])
    V[f"{t}_psn_med"] = f(mc["PSRRn"]["P50"]); V[f"{t}_cme_sd"] = f(mc["CME"]["STD"] * 1e3)
    cs = corner_stats(M)
    c = "prec" if tag == "pre" else "postc"
    for k in ("A0min", "A0max", "GBWmin", "GBWmax", "PMmin", "PMmax", "cme"):
        V[f"{c}_{k}"] = f(cs[k])
    V[f"{c}_Pmin"] = f(cs["Pmin"], 0); V[f"{c}_Pmax"] = f(cs["Pmax"], 0); V[f"{c}_cmpk"] = f(cs["cmpk"], 2)
    V[f"{c}_nlow_word"] = "corner" if cs["nlow"] == 1 else "corners"
    V[f"{c}_n80"] = str(cs["n80"]); V[f"{c}_n80low"] = str(cs["n80low"]); V[f"{c}_nlow"] = str(cs["nlow"])
    assert set(cs["low_temps"]) <= {125}, f"GBW<70 MHz outside 125 C in {tag}: text must change"
    assert cs["cmpk"] < 0.05, f"CM closed-loop peaking {cs['cmpk']:.2f} dB in {tag}: text claims none"
V["gbw_drop"] = f(100 * (1 - post["ac"]["GBW"] / pre["ac"]["GBW"]))
V["pm_drop"] = f(pre["ac"]["PM"] - post["ac"]["PM"])

# ---------------- CMFB loop (design.json)
cl = D["cmloop"]
V["cm_T0"] = f(cl["T0"]); V["cm_UGB"] = f(cl["UGB"] / 1e6, 2); V["cm_PM"] = f(cl["PM"])
cc = [x for x in cl["corners"] if x["PM"]]
V["cmc_PMmin"] = f(min(x["PM"] for x in cc)); V["cmc_UGBmin"] = f(min(x["UGB"] for x in cc) / 1e6, 2)
V["cmc_UGBmax"] = f(max(x["UGB"] for x in cc) / 1e6, 2)

# ---------------- saturation margins over the 45 corners (design.json op_corners)
sig = {"M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7A", "M8A", "M7B", "M8B"}
worst_sig = min(((v, m, c) for c in D["op_corners"] for m, v in c["margins"].items() if m in sig), key=lambda x: x[0])
worst_aux = min(((v, m, c) for c in D["op_corners"] for m, v in c["margins"].items() if m not in sig), key=lambda x: x[0])
cname = lambda c: f"{c['corner']}, \\SI{{{c['temp']}}}{{\\celsius}}, \\SI{{{c['vdd']}}}{{V}}"
V["sigmargin"] = f(worst_sig[0] * 1e3, 0); V["sigmargin_dev"] = worst_sig[1].replace("M", "M_{", 1) + "}"
V["sigmargin_corner"] = cname(worst_sig[2])
V["auxmargin"] = f(-worst_aux[0] * 1e3, 0)
V["cmc_T0min"] = f(min(x["T0"] for x in cl["corners"]))
aux_bad = sorted({m for c in D["op_corners"] for m, v in c["margins"].items() if m not in sig and v < 0})
assert worst_sig[0] > 0, "a signal-path device is in triode at some corner: text must change"
assert all(c["vdd"] == 1.62 for c in D["op_corners"] for m, v in c["margins"].items() if m not in sig and v < 0), \
    "auxiliary devices in triode outside the 1.62 V corners: text must change"
V["mc0margin"] = f(1e3 * min(c["margins"][m] for c in D["op_corners"] for m in ("MC0A", "MC0B")), 0)
assert min(c["margins"][m] for c in D["op_corners"] for m in ("MC0A", "MC0B")) > 0, "CMFB tail in triode: text must change"
V["aux_bad"] = ", ".join("$" + m.replace("MC", "M_{C").replace("MB", "M_{B") + "}$" for m in aux_bad)

# ---------------- hand analysis from the OP
op = D["op"]
g = lambda m, k: abs(op[m][k])
gm1 = g("M1", "gm"); ro1 = 1 / g("M1", "gds")
a3 = g("M3", "gm") / g("M3", "gds"); a5 = g("M5", "gm") / g("M5", "gds")
ro7 = 1 / (g("M7A", "gds") + g("M7B", "gds"))
rdn, rup = a3 * ro1, a5 * ro7
V["gm1"] = f(gm1 * 1e6, 0); V["ro1"] = f(ro1 / 1e3, 0); V["a3"] = f(a3, 0); V["a5"] = f(a5, 0)
V["ro7"] = f(ro7 / 1e3, 0); V["rdn"] = f(rdn / 1e6); V["rup"] = f(rup / 1e6)
V["a0hand"] = f(20 * math.log10(gm1 * rdn * rup / (rdn + rup)))
V["gbwhand"] = f(gm1 / (2 * math.pi * 2e-12) / 1e6)
kgmc = g("M7B", "id") / g("MCD2", "id") * g("MC2", "gm")         # k * gm of one vocm-side sense device
V["kgmc"] = f(kgmc * 1e6, 0); V["mv_per_ua"] = f(1e-6 / kgmc * 1e3, 1)

# ---------------- optimization grid
cg = [r for r in B["opt_comb"] if r.get("A0min")]
V["grid_a0min_lo"] = f(min(r["A0min"] for r in cg)); V["grid_a0min_hi"] = f(max(r["A0min"] for r in cg))

# ---------------- layout iteration (diag.json)
dg = B["diag"]
V["d_sch"] = f(dg["schematic"]["CMERR"] * 1e3); V["d_cx"] = f(dg["cx"]["CMERR"] * 1e3)
V["d_v1"] = f(dg["v1"]["rcx"]["CMERR"] * 1e3); V["d_vssshort"] = f(dg["v1"]["vss_R_shorted"]["CMERR"] * 1e3)
V["d_v2"] = f(dg["v2"]["rcx"]["CMERR"] * 1e3)
V["d_v1_vos"] = f(dg["v1"]["rcx"]["VOS"] * 1e6); V["d_vss_vos"] = f(dg["v1"]["vss_R_shorted"]["VOS"] * 1e6)
V["d_v2_vos"] = f(dg["v2"]["rcx"]["VOS"] * 1e6)
V["d_sch_gbw"] = f(dg["schematic"]["GBW"] / 1e6); V["d_cx_gbw"] = f(dg["cx"]["GBW"] / 1e6)
V["d_v1_gbw"] = f(dg["v1"]["rcx"]["GBW"] / 1e6); V["d_vss_gbw"] = f(dg["v1"]["vss_R_shorted"]["GBW"] / 1e6)
V["d_v2_gbw"] = f(dg["v2"]["rcx"]["GBW"] / 1e6)
V["d_gbw_pct"] = f(100 * (1 - dg["v1"]["rcx"]["GBW"] / dg["v1"]["vss_R_shorted"]["GBW"]))
V["vss_v1"] = str(dg["v1"]["supply_access_points"]["vss"]); V["vss_v2"] = str(dg["v2"]["supply_access_points"]["vss"])
V["ir_max"] = f(dg["v2"]["ir_drop_mV"]["nmos_8x1_ibias_group_max"], 2)
# cross-check the diag numbers against the post-layout suite run on the same netlist
assert abs(dg["v2"]["rcx"]["CMERR"] - post["ac"]["VOCM_ERR"]) < 2e-4, (dg["v2"]["rcx"]["CMERR"], post["ac"]["VOCM_ERR"])
if "metrics" in B.get("post_v1", {}):
    assert abs(dg["v1"]["rcx"]["CMERR"] - B["post_v1"]["metrics"]["ac"]["VOCM_ERR"]) < 2e-4
if "metrics" in B.get("post_c", {}):
    assert abs(dg["cx"]["CMERR"] - B["post_c"]["metrics"]["ac"]["VOCM_ERR"]) < 2e-4

# ---------------- device table
names = {"M0": "M_0", "M1": "M_{1,2}", "M3": "M_{3,4}", "M5": "M_{5,6}", "M7A": "M_{7A,8A}", "M7B": "M_{7B,8B}",
         "MC0A": "M_{C0A,B}", "MC1": "M_{C1,3}", "MC2": "M_{C2,4}", "MCD1": "M_{CD1}", "MCD2": "M_{CD2}",
         "MB1": "M_{B1}", "MB2": "M_{B2}", "MB3": "M_{B3}", "MB4": "M_{B4}", "MB5": "M_{B5}", "MB6": "M_{B6}",
         "MB7": "M_{B7}", "MB8": "M_{B8}"}
fin = D["final"]
rows = []
for m, nm in names.items():
    t = D["topo"][m][0] + ("$_\\text{lvt}$" if m in D["lvt"] else "")
    p, o = fin[m], op[m]
    idd = abs(o["id"])
    W = f"{p['W']:g}"; L = f"{p['L']:g}"
    rows.append(f"${nm}$ & {t} & {W}/{L} & {p['nf']} & {idd*1e6:.1f} & {o['gm']/idd:.1f} & "
                f"{(abs(o['vds'])-abs(o['vdsat']))*1e3:.0f} & {o['gm']/o['gds']:.0f} \\\\")
V["devtable"] = r"""\begin{table}[t]
\centering
\caption{Final device sizes and operating point (tt, \SI{27}{\celsius}, schematic). Margin $=|V_{DS}|-|V_{DS,sat}|$.}
\label{tab:dev}
\footnotesize
\setlength{\tabcolsep}{2.4pt}
\begin{tabular}{@{}lccccccc@{}}
\toprule
Dev. & & $W/L$ (\si{\micro\meter}) & $n_f$ & $I_D$ (\si{\micro\ampere}) & $\frac{g_m}{I_D}$ & Margin (mV) & $\frac{g_m}{g_{ds}}$ \\
\midrule
""" + "\n".join(rows) + r"""
\bottomrule
\end{tabular}
\end{table}"""

# ---------------- iteration table
it = B["iterations"]["steps"]
short = ["First cut ($g_m/I_D$), tail \\SI{120}{\\micro\\ampere}", "+ headroom re-allocation",
         "+ $M_{B5}$ $L$: 1.0 $\\rightarrow$ \\SI{1.3}{\\micro\\meter}", "+ length search ($L_{5,6}$ = \\SI{1}{\\micro\\meter})",
         "+ \\SI{140}{\\micro\\ampere}, $L_{5,6}$ 1.25, $L_{7A,8A}$ \\SI{1.5}{\\micro\\meter}", "+ stacked $V_{bnc}$ diodes (final)"]
assert len(short) == len(it)
rows = []
for s, r in zip(short, it):
    ss = f"{r['A0_ss125']:.1f}" if r["A0_ss125"] is not None else "--"
    cp = f"${r['CMPM']:.1f}^\\circ$" if r["CMPM"] is not None else "--"
    rows.append(f"{s} & {r['A0']:.1f} & {r['GBW']/1e6:.1f} & ${r['PM']:.1f}^\\circ$ & {ss} & {cp} \\\\")
V["itertable"] = r"""\begin{table}[t]
\centering
\caption{Design iterations (schematic, tt, \SI{27}{\celsius}; last-but-one column: $A_0$ at ss, \SI{125}{\celsius}, \SI{1.62}{V})}
\label{tab:iter}
\footnotesize
\setlength{\tabcolsep}{2.2pt}
\resizebox{\columnwidth}{!}{%
\begin{tabular}{@{}lccccc@{}}
\toprule
Step & $A_0$ (dB) & GBW (MHz) & PM & $A_0^{ss,125}$ & CMFB PM \\
\midrule
""" + "\n".join(rows) + r"""
\bottomrule
\end{tabular}}
\end{table}"""

tpl = open("main_template.tex").read()
keys = set(re.findall(r"<<(\w+)>>", tpl))
missing = keys - set(V)
assert not missing, f"no value for markers: {sorted(missing)}"
out = re.sub(r"<<(\w+)>>", lambda m: V[m.group(1)], tpl)
open("main.tex", "w").write(out)
json.dump(V, open("data/text_values.json", "w"), indent=1)
print(f"main.tex written, {len(keys)} markers filled")

# project README (same values; plain text, so strip LaTeX from the few values that carry it)
if os.path.exists("readme_template.md"):
    rt = open("readme_template.md").read()
    rkeys = set(re.findall(r"<<(\w+)>>", rt))
    missing = rkeys - set(V)
    assert not missing, f"README: no value for markers: {sorted(missing)}"
    plain = lambda v: re.sub(r"\\num\{([^}]*)\}", r"\1", v).replace("$", "").replace("\\times", " × ")
    open("README_project.md", "w").write(re.sub(r"<<(\w+)>>", lambda m: plain(V[m.group(1)]), rt))
    print(f"README_project.md written, {len(rkeys)} markers filled")
