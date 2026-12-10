#!/usr/bin/env python3
"""Fill main_template.tex from data/bundle.json -> main.tex.
Every <<marker>> is computed here, and every claim the prose makes is asserted,
so a rerun with new data either yields a consistent report or fails loudly."""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
b = json.load(open(os.path.join(HERE, "data", "bundle.json")))
m, cs, h = b["metrics"], b["corners"], b["history"]
cfg = b["config"]
V = {}

def f(x, n=2):
    return f"{x:.{n}f}"

def sgn(x, n):
    """signed number with a typographic minus, for text/table mode"""
    t = f"{x:+.{n}f}"
    return t.replace("-", "$-$")


# ---------------- identity / architecture ----------------
V["author"] = os.environ.get("REPORT_AUTHOR", "AuroralDiffraction")
src = open(os.path.join(HERE, "..", "rtl", "uart_top.v")).read()
aw = int(re.search(r"parameter FIFO_AW\s*=\s*(\d+)", src).group(1))
ddiv = int(re.search(r"DEFAULT_DIV\s*=\s*16'd(\d+)", src).group(1))
V["fifo_aw"], V["fifo_depth"], V["default_div"] = str(aw), str(2 ** aw), str(ddiv)
V["edff"] = str(b["synth"]["by_type"].get("sky130_fd_sc_hd__edfxtp_1", 0))
assert int(V["edff"]) == 2 * 8 * 2 ** aw, "FIFO storage should be 2 x 8 x depth enable flops"

# baud table
rates = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600]
rows, ok_both, bad = [], [], []
for r in rates:
    cells = []
    errs = []
    for fc in (50e6, 100e6):
        d = max(1, round(fc / (16 * r)))
        e = (fc / (16 * d) - r) / r * 100
        errs.append(e)
        cells += [str(d), sgn(e, 2) + r"\,\%"]
    rows.append(f"{r:,}".replace(",", "\\,") + " & " + " & ".join(cells) + r" \\")
    if all(abs(e) <= 2 for e in errs):
        ok_both.append(r)
    for fc, e in zip((50, 100), errs):
        if abs(e) > 2:
            bad.append((r, fc, e))
V["baud_rows"] = "\n".join(rows)
def rate_txt(r):
    return f"{r // 1000}\\,k" if r % 1000 == 0 else (f"{r/1000:g}\\,k" if r >= 1000 else str(r))
assert ok_both and ok_both == rates[:len(ok_both)], "ok rates should be a prefix of the list"
V["baud_ok"] = (f"every listed rate up to {ok_both[-1]:,}".replace(",", "\\,")
                + r"\,baud meets at both clocks")
worst = max(bad, key=lambda t: abs(t[2])) if bad else None
V["baud_bad"] = (f"{len(bad)} of the {2 * len(rates)} rate/clock combinations in Table~\\ref{{tab:baud}} exceed $\\pm$2\\,\\%, "
                 f"the worst being " + f"{worst[0]:,}".replace(",", "\\,") + f"\\,baud at \\SI{{{worst[1]}}}{{MHz}} ({sgn(worst[2], 1)}\\,\\%)")
assert bad, "prose says high rates are coarse"

# ---------------- verification ----------------
rt, gl = b["sim_rtl"], b["sim_gls"]
assert rt["passed"] and rt["errors"] == 0 and rt["lint_clean"]
assert gl and gl["passed"] and gl["errors"] == 0 and gl["checks"] == rt["checks"]
assert gl["tolerance"] == rt["tolerance"], "prose: GLS gives the same tolerance sweep"
assert len(rt["tests"]) == 10, "table lists ten tests"
V["checks"], V["frames"] = str(rt["checks"]), str(rt["frames"])
tol = {int(k): v for k, v in rt["tolerance"].items()}
okk = sorted(k for k, v in tol.items() if v == 8)
lo, hi = min(okk), max(okk)
assert okk == list(range(lo, hi + 1)), "tolerance window must be contiguous"
assert lo <= -3 and hi >= 3 and lo >= -5 and hi <= 5, "prose: about +-4 %, consistent with 4.3 %"
V["tol_lo"], V["tol_hi"] = f"$-${abs(lo)}" if lo < 0 else str(lo), str(hi)
V["bit_meas"], V["bit_exp"] = f(rt["bit_meas"], 0), f(rt["bit_exp"], 0)
assert 0 < rt["bit_exp"] - rt["bit_meas"] < rt["bit_exp"] / 16, "prose: start bit shorter by < 1/16 bit"
V["gls_cells"] = f"{m['design__instance__count']:,}".replace(",", "\\,")

# ---------------- flow ----------------
vv = b["versions"]
V["v_librelane"] = vv["librelane"]
V["v_yosys"] = vv["yosys"].split(" (")[0]
V["v_openroad"] = vv["openroad"].replace("_", r"\_")
V["v_magic"] = vv["magic"]
V["v_klayout"] = vv["klayout"].replace("KLayout ", "")
V["v_netgen"] = " ".join(vv["netgen"].split()[:2])
V["v_verilator"] = " ".join(vv["verilator"].split()[:2])
V["flow_steps"] = str(b["flow_steps"])
V["runtime_min"] = f(b["flow_runtime_s"] / 60, 1)
rs = b["resolved"]
assert abs(rs["CLOCK_PERIOD"] - 10) < 1e-9
V["io_pct"] = f"{rs['IO_DELAY_CONSTRAINT']:g}"
assert abs(rs["IO_DELAY_CONSTRAINT"] / 100 * rs["CLOCK_PERIOD"] - 2.0) < 1e-9, "prose: 2 ns I/O delay"
assert abs(rs["MAX_TRANSITION_CONSTRAINT"] - 0.75) < 1e-9
V["max_fanout"] = str(rs["MAX_FANOUT_CONSTRAINT"])
V["core_util"], V["pl_density"] = str(cfg["FP_CORE_UTIL"]), str(cfg["PL_TARGET_DENSITY_PCT"])
BRK = r"\_\allowbreak{}"   # let long identifiers wrap in narrow table columns
V["pnr_corners"] = ", ".join(r"\texttt{" + c.replace("_", BRK) + "}" for c in cfg["PNR_CORNERS"])
V["excluded"] = ", ".join(r"\texttt{" + c.replace("sky130_fd_sc_hd__", "").replace("_", BRK) + "}"
                          for c in cfg["EXTRA_EXCLUDED_CELLS"])
V["slew_pct"], V["grt_slew_pct"] = str(cfg["DESIGN_REPAIR_MAX_SLEW_PCT"]), str(cfg["GRT_DESIGN_REPAIR_MAX_SLEW_PCT"])
V["cts_cluster"] = str(cfg["CTS_SINK_CLUSTERING_SIZE"])
assert cfg["RUN_HEURISTIC_DIODE_INSERTION"] is False and cfg["DIODE_ON_PORTS"] == "in"

# ---------------- iterations ----------------
assert len(h) == 7, "prose describes seven runs"
for r in h:
    assert r["drc"] == 0 and r["lvs"] == 0, "prose: every run DRC/LVS clean"
r1, r2, r3, r4, r5, r6, r7 = h
assert r1["setup_ws"] < 0 and r2["setup_ws"] == r1["setup_ws"] and r2["slew_vio"] == r1["slew_vio"]
assert r3["setup_ws"] > 0 and r3["slew_vio"] > 0 and r3["fanout_vio"] > 0
assert r4["fanout_vio"] == 0 and 0 < r4["slew_vio"] < r3["slew_vio"] and r4["diodes"] < r3["diodes"] / 10
assert 0 < r5["slew_vio"] < r4["slew_vio"] and r6["slew_vio"] == 0 and r6["fanout_vio"] == 0
assert 0 < r6["setup_ws"] < 0.1 and r7["setup_ws"] > 1.0 and r7["slew_vio"] == 0
V["r1_ws_abs"], V["r1_slew"] = f(abs(r1["setup_ws"])), str(r1["slew_vio"])
V["r3_slew"], V["r3_fan"], V["r3_diodes"] = str(r3["slew_vio"]), str(r3["fanout_vio"]), str(r3["diodes"])
V["r4_slew"], V["r5_slew"] = str(r4["slew_vio"]), str(r5["slew_vio"])
V["r6_ws"] = f(r6["setup_ws"], 3)
V["r7_extra_cells"] = str(r7["cells"] - r6["cells"])
notes = [
    "Initial configuration: default repair corners, heuristic antenna diodes on.",
    r"\texttt{PNR\_CORNERS} tt/ss/ff, post-GRT repair and resizer: no change (resizer already used all STA corners).",
    r"Exclude delay cells \texttt{clkdlybuf4s*}, \texttt{dlygate*}, \texttt{dlymetal*}: setup closed.",
    r"Heuristic diodes off, slew margin 30/25\,\%, CTS clusters $\le$\,10: fanout fixed.",
    r"Repair at worst-RC corners (\texttt{max\_ss}, \texttt{min\_ff}), slew margin 35/30\,\%.",
    r"Exclude \texttt{buf\_1}, \texttt{clkbuf\_1}, \texttt{*\_0}; GRT slew margin 40\,\%: all clean.",
    r"RTL: baud generator as down-counter with registered $\mathrm{DIV}-1$ (final).",
]
rows = []
for i, r in enumerate(h):
    tns = r["setup_tns"]
    rows.append(f"{i+1} & & {r['cells']:,} & {r['setup_ws']:+.3f} & {tns:.2f} & {r['slew_vio']} & "
                f"{r['fanout_vio']} & {r['diodes']} & {notes[i]} \\\\".replace(",", "{,}", 1) if False else
                f"{i+1} & & {r['cells']} & {sgn(r['setup_ws'], 3)} & {sgn(tns, 2) if tns else '0.00'} & {r['slew_vio']} & "
                f"{r['fanout_vio']} & {r['diodes']} & {notes[i]} \\\\")
V["iter_rows"] = "\n".join(rows)
# notes must describe the configs actually used
assert r1["heuristic_diodes"] and not r4["heuristic_diodes"]
assert not r2["excluded"] and r3["excluded"] and len(r6["excluded"]) > len(r5["excluded"])
assert "max_ss_100C_1v60" in r5["pnr_corners"] and "nom_ss_100C_1v60" in r4["pnr_corners"]

# ---------------- final results ----------------
bbox = [float(x) for x in m["design__die__bbox"].split()]
V["die_w"], V["die_h"] = f(bbox[2] - bbox[0], 1), f(bbox[3] - bbox[1], 1)
V["die_area_mm2"] = f(m["design__die__area"] / 1e6, 4)
V["cells_logic"] = str(m["design__instance__count__stdcell"])
V["ffs"] = str(m["design__instance__count__class:sequential_cell"])
assert int(V["ffs"]) == b["cell_groups"]["flip-flop"]
V["buffers"] = str(b["cell_groups"]["buffer"] + b["cell_groups"]["clock buffer"])
V["diodes"] = str(b["cell_groups"]["antenna diode"])
V["util"] = f(m["design__instance__utilization__stdcell"] * 100, 1)
V["syn_cells"] = str(b["synth"]["cells"])
V["syn_area"] = f"{b['synth']['area']:,.0f}".replace(",", "\\,")
V["syn_seq_pct"] = f(b["synth"]["seq_area"] / b["synth"]["area"] * 100, 0)
V["skew"] = f(m["clock__skew__worst_setup"], 3)

order = sorted(cs, key=lambda c: cs[c]["setup_ws"])
wsc = order[0]
V["ws_setup"], V["ws_setup_corner"] = f(cs[wsc]["setup_ws"], 3), r"\texttt{" + wsc.replace("_", r"\_") + "}"
assert abs(cs[wsc]["setup_ws"] - m["timing__setup__ws"]) < 1e-3
hsc = min(cs, key=lambda c: cs[c]["hold_ws"])
V["ws_hold"], V["ws_hold_corner"] = f(cs[hsc]["hold_ws"], 3), r"\texttt{" + hsc.replace("_", r"\_") + "}"
assert "ff" in hsc, "prose: worst hold at the fast corner"
assert all(c["setup_ws"] > 0 and c["hold_ws"] > 0 and c["setup_vio"] == 0 and c["hold_vio"] == 0
           and c["cap_vio"] == 0 for c in cs.values()), "prose: all nine corners clean"
assert len(cs) == 9
for k in ("design__max_slew_violation__count", "design__max_cap_violation__count",
          "design__max_fanout_violation__count", "magic__drc_error__count", "klayout__drc_error__count",
          "design__lvs_error__count", "design__xor_difference__count", "antenna__violating__nets"):
    assert m[k] == 0, k
assert b["lvs_unique"]
r2r = min(c["setup_r2r"] for c in cs.values())
V["ws_r2r"] = f(r2r, 2)
V["tt_setup"], V["tt_hold"] = f(cs["nom_tt_025C_1v80"]["setup_ws"], 2), f(cs["nom_tt_025C_1v80"]["hold_ws"], 3)
V["fmax_ss"] = f"{1000 / (10 - min(cs[c]['setup_r2r'] for c in cs if '_ss_' in c)):.0f}"
V["fmax_tt"] = f"{1000 / (10 - min(cs[c]['setup_r2r'] for c in cs if '_tt_' in c)):.0f}"

p = b["paths"]
ps = p[wsc + "_setup"]
assert wsc == "max_ss_100C_1v60", "prose names max_ss as the limiting corner"
assert ps.get("start_reg", "").startswith("u_rxf.rptr") and ps["end"].startswith("rdata"), ps
V["crit_start"] = ps["start_reg"].replace("_", r"\_")
V["crit_end"] = ps["end"].replace("_", r"\_")
for c in ("nom_tt_025C_1v80", "min_ff_n40C_1v95"):
    assert p[c + "_setup"]["start"].startswith("addr") and p[c + "_setup"]["end"].startswith("rdata")
ph = p[hsc + "_hold"]
assert ph.get("start_reg", "").startswith("u_baud.cnt") and ph.get("end_reg") == ph.get("start_reg"), ph
V["hold_endpoints"], V["hold_bufs"] = str(b["hold_repair"]["endpoints"]), str(b["hold_repair"]["buffers"])
assert b["hold_repair"]["buffers"] > 0

pw = b["power_tt"]
tot = pw["Total"]["total"]
V["p_total"] = f(tot * 1e3, 2)
V["p_int"] = f(pw["Total"]["internal"] * 1e3, 2)
V["p_sw"] = f(pw["Total"]["switching"] * 1e3, 2)
V["p_leak_nw"] = f(pw["Total"]["leakage"] * 1e9, 1)
V["p_seq_pct"] = f(pw["Sequential"]["total"] / tot * 100, 0)
V["p_clk_pct"] = f(pw["Clock"]["total"] / tot * 100, 0)
V["p_comb_pct"] = f(pw["Combinational"]["total"] / tot * 100, 0)
assert pw["Sequential"]["total"] > pw["Clock"]["total"] > pw["Combinational"]["total"], "figure order"
V["ir_mv"] = f(m["design_powergrid__drop__worst__net:VPWR"] * 1e3, 2)
V["wl_mm"] = f(m["route__wirelength"] / 1000, 1)
V["vias"] = f"{m['route__vias']:,}".replace(",", "\\,")

# ---------------- fill ----------------
tpl = open(os.path.join(HERE, "main_template.tex"), encoding="utf-8").read()
missing = sorted(set(re.findall(r"<<(\w+)>>", tpl)) - set(V))
assert not missing, f"unknown markers: {missing}"
out = re.sub(r"<<(\w+)>>", lambda mm: V[mm.group(1)], tpl)
open(os.path.join(HERE, "main.tex"), "w", encoding="utf-8").write(out)
unused = sorted(set(V) - set(re.findall(r"<<(\w+)>>", tpl)))
print(f"main.tex written ({len(V)} values; unused: {unused})")
