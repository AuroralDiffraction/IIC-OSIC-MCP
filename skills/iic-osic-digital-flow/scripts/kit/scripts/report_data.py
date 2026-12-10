#!/usr/bin/env python3
"""Collect every number the report uses into report/data/bundle.json (any top module).
Usage: report_data.py [final_run_tag]      (inside the container; default: newest run)
Convention: logs/sim_rtl.log (sim_rtl.sh | tee), logs/sim_gls_<tag>.log, logs/flow_<tag>.log
Sources: LibreLane run dirs (metrics.json, STA summary/power/path reports, yosys stat),
the RTL and gate-level simulation logs, the flow logs (runtime) and all earlier runs."""
import json, os, re, sys, glob, gzip, datetime

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAG = sys.argv[1] if len(sys.argv) > 1 else sorted(os.listdir(os.path.join(PROJ, "librelane", "runs")), key=lambda t: os.path.getmtime(os.path.join(PROJ, "librelane", "runs", t)))[-1]
RUN = os.path.join(PROJ, "librelane", "runs", TAG)
OUT = os.path.join(PROJ, "report", "data", "bundle.json")

def step_dir(pattern):
    c = sorted(glob.glob(os.path.join(RUN, pattern)),
               key=lambda p: int(os.path.basename(p).split("-")[0]))
    return c[-1] if c else None

b = {"run": TAG}
m = json.load(open(os.path.join(RUN, "final", "metrics.json")))
b["metrics"] = m
b["config"] = json.load(open(os.path.join(PROJ, "librelane", "config.json")))
rc = json.load(open(os.path.join(RUN, "resolved.json")))
DESIGN = rc["DESIGN_NAME"]
b["design"] = DESIGN
b["resolved"] = {k: rc.get(k) for k in ["CLOCK_PERIOD", "PNR_CORNERS", "STA_CORNERS", "DEFAULT_CORNER",
                 "MAX_TRANSITION_CONSTRAINT", "MAX_FANOUT_CONSTRAINT", "IO_DELAY_CONSTRAINT",
                 "CLOCK_UNCERTAINTY_CONSTRAINT", "FP_CORE_UTIL", "PL_TARGET_DENSITY_PCT",
                 "EXTRA_EXCLUDED_CELLS", "SYNTH_STRATEGY", "FP_PDN_VPITCH", "FP_PDN_HPITCH",
                 "RT_MAX_LAYER", "STD_CELL_LIBRARY", "PDK"]}

# ---- synthesis statistics
st = json.load(open(os.path.join(step_dir("*-yosys-synthesis"), "reports", "stat.json")))
top = st["modules"]["\\" + DESIGN]
b["synth"] = {"cells": top["num_cells"], "area": top["area"], "seq_area": top["sequential_area"],
              "by_type": top["num_cells_by_type"], "yosys": st["creator"]}

# ---- STA summary per corner (post-PnR, RCX parasitics)
sta = step_dir("*-openroad-stapostpnr")
corners = {}
for line in open(os.path.join(sta, "summary.rpt"), encoding="utf-8"):
    f = [x.strip() for x in line.split("│")]
    if len(f) >= 13 and re.match(r"(nom|min|max)_", f[1]):
        corners[f[1]] = {"hold_ws": float(f[2]), "hold_r2r": float(f[3]), "hold_tns": float(f[4]),
                         "hold_vio": int(f[5]), "setup_ws": float(f[7]), "setup_r2r": float(f[8]),
                         "setup_tns": float(f[9]), "setup_vio": int(f[10]), "cap_vio": int(f[12]),
                         "slew_vio": int(f[13]) if len(f) > 13 and f[13].isdigit() else None}
b["corners"] = corners

def first_path(rpt):
    txt = open(rpt).read()
    sp = re.search(r"Startpoint: (\S+)(.*)", txt); ep = re.search(r"Endpoint: (\S+)(.*)", txt)
    sl = re.search(r"([-\d.]+)\s+slack", txt); ar = re.search(r"([-\d.]+)\s+data arrival time", txt)
    return {"start": sp.group(1), "start_kind": sp.group(2).strip(), "end": ep.group(1),
            "end_kind": ep.group(2).strip(), "slack": float(sl.group(1)), "arrival": float(ar.group(1))}

nl = open(os.path.join(RUN, "final", "nl", f"{DESIGN}.nl.v")).read()
def q_net(inst):   # map a flip-flop instance to the RTL register bit it holds
    mm = re.search(r"\s" + re.escape(inst) + r" \((?:.|\n)*?\.Q\(([^)]*)\)", nl)
    return mm.group(1).strip().lstrip("\\").strip() if mm else inst

b["paths"] = {}
for c in [c for c in ["max_ss_100C_1v60", "nom_tt_025C_1v80", "min_ff_n40C_1v95"] if os.path.isdir(os.path.join(sta, c))]:
    p = first_path(os.path.join(sta, c, "max.rpt"))
    for k in ("start", "end"):
        if p[k].startswith("_"):
            p[k + "_reg"] = q_net(p[k])
    b["paths"][c + "_setup"] = p
    h = first_path(os.path.join(sta, c, "min.rpt"))
    for k in ("start", "end"):
        if h[k].startswith("_"):
            h[k + "_reg"] = q_net(h[k])
    b["paths"][c + "_hold"] = h

# ---- power breakdown at the typical corner
pw = {}
for line in open(os.path.join(sta, "nom_tt_025C_1v80", "power.rpt")):
    f = line.split()
    if f and f[0] in ("Sequential", "Combinational", "Clock", "Total") and len(f) >= 5:
        try:
            pw[f[0]] = {"internal": float(f[1]), "switching": float(f[2]),
                        "leakage": float(f[3]), "total": float(f[4])}
        except ValueError:
            pass
b["power_tt"] = pw

# ---- final cell mix (post-PnR netlist)
mix = {}
for cell in re.findall(r"sky130_fd_sc_hd__(\w+?) ", nl):
    mix[cell] = mix.get(cell, 0) + 1
groups = {"fill/decap/tap": 0, "antenna diode": 0, "clock buffer": 0, "buffer": 0,
          "flip-flop": 0, "logic": 0}
for c, n in mix.items():
    if c.startswith(("fill", "decap", "tapvpwrvgnd")): groups["fill/decap/tap"] += n
    elif c.startswith("diode"): groups["antenna diode"] += n
    elif c.startswith("clkbuf_16") or c.startswith("clkbuf_8"): groups["clock buffer"] += n
    elif c.startswith(("buf", "clkbuf")): groups["buffer"] += n
    elif c.startswith(("df", "edf")): groups["flip-flop"] += n
    else: groups["logic"] += n
b["cell_groups"] = groups
b["clock_tree_buffers"] = len(re.findall(r"sky130_fd_sc_hd__clkbuf_\w+ clkbuf_", nl))

# ---- simulations
def parse_sim(path):
    if not os.path.exists(path):
        return None
    t = open(path).read()
    r = re.search(r"RESULT: (\d+) checks, (\d+) errors", t)
    tol = {int(a): int(b_) for a, b_ in re.findall(r"TOL sender (-?\d+) %: (\d+)/8", t)}
    bit = re.search(r"measured bit .*?= ([\d.]+) ns, expected ([\d.]+) ns", t)
    tests = re.findall(r"^(T\d+ .*)$", t, re.M)
    if not r:
        return {"passed": False, "raw_tail": t[-2000:]}
    d = {"checks": int(r.group(1)), "errors": int(r.group(2)), "passed": "TEST PASSED" in t,
         "tests": tests, "lint_clean": "LINT CLEAN" in t}
    # optional design-specific extras (UART example): tolerance sweep, measured bit time
    if tol:
        d["tolerance"] = tol
    if bit:
        d["bit_meas"], d["bit_exp"] = float(bit.group(1)), float(bit.group(2))
    return d
b["sim_rtl"] = parse_sim(os.path.join(PROJ, "logs", "sim_rtl.log"))
b["sim_gls"] = parse_sim(os.path.join(PROJ, "logs", f"sim_gls_{TAG}.log"))

# ---- hold repair after CTS
hl = open(glob.glob(os.path.join(step_dir("*-openroad-resizertimingpostcts"), "*.log"))[0]).read()
mh = re.findall(r"Found (\d+) endpoints with hold violations", hl)
mb = re.findall(r"Inserted (\d+) hold buffers", hl)
b["hold_repair"] = {"endpoints": int(mh[0]) if mh else 0, "buffers": int(mb[0]) if mb else 0}

# ---- LVS / DRC text evidence
lvs = open(os.path.join(step_dir("*-netgen-lvs"), "netgen-lvs.log")).read()
b["lvs_unique"] = "Circuits match uniquely" in lvs

# ---- flow runtime and step count
lp = os.path.join(PROJ, "logs", f"flow_{TAG}.log")
log = open(lp).read() if os.path.exists(lp) else ""
ts = re.findall(r"(?:START|DONE rc=\d+) (\S+)", log)
if len(ts) >= 2:
    t0, t1 = (datetime.datetime.fromisoformat(x) for x in ts[:2])
    b["flow_runtime_s"] = (t1 - t0).total_seconds()
b["flow_steps"] = len([d for d in os.listdir(RUN) if re.match(r"\d+-", d)])

# ---- all runs (iteration history)
hist = []
for r in sorted(glob.glob(os.path.join(PROJ, "librelane", "runs", "run*")),
                key=lambda p: int(re.sub(r"\D", "", os.path.basename(p)) or 0)):
    mp = os.path.join(r, "final", "metrics.json")
    if not os.path.exists(mp):
        continue
    mm = json.load(open(mp))
    rr = json.load(open(os.path.join(r, "resolved.json")))
    nlr = open(os.path.join(r, "final", "nl", f"{rr['DESIGN_NAME']}.nl.v")).read()
    hist.append({"run": os.path.basename(r),
                 "cells": mm.get("design__instance__count__stdcell"),
                 "area": mm.get("design__instance__area__stdcell"),
                 "setup_ws": mm.get("timing__setup__ws"), "setup_tns": mm.get("timing__setup__tns"),
                 "hold_ws": mm.get("timing__hold__ws"),
                 "setup_vio": mm.get("timing__setup_vio__count"),
                 "slew_vio": mm.get("design__max_slew_violation__count"),
                 "fanout_vio": mm.get("design__max_fanout_violation__count"),
                 "diodes": nlr.count("sky130_fd_sc_hd__diode_2 "),
                 "drc": (mm.get("magic__drc_error__count") or 0) + (mm.get("klayout__drc_error__count") or 0),
                 "lvs": mm.get("design__lvs_error__count"),
                 "pnr_corners": rr.get("PNR_CORNERS"), "excluded": rr.get("EXTRA_EXCLUDED_CELLS"),
                 "heuristic_diodes": rr.get("RUN_HEURISTIC_DIODE_INSERTION")})
b["history"] = hist

# ---- tool versions
def ver(cmd):
    try:
        return os.popen(cmd + " 2>&1").read().strip().splitlines()[0]
    except Exception:
        return None
b["versions"] = {"librelane": ver("python3 -c 'import librelane;print(librelane.__version__)'"),
                 "yosys": ver("yosys -V"), "openroad": ver("openroad -version | tail -1"),
                 "magic": ver("magic --version"), "netgen": ver("netgen -batch quit | grep -i 'netgen.*[0-9]'"),
                 "klayout": ver("klayout -v"), "iverilog": ver("iverilog -V 2>&1 | grep Icarus"),
                 "verilator": ver("verilator --version")}

os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(b, open(OUT, "w"), indent=1)
print("wrote", OUT, f"({os.path.getsize(OUT)//1024} kB)")
for k in ("synth", "power_tt", "cell_groups", "flow_runtime_s", "flow_steps", "lvs_unique"):
    v = b.get(k)
    print(k, "=", {kk: vv for kk, vv in v.items() if kk != "by_type"} if isinstance(v, dict) else v)
print("paths:", {k: (v["start"], v.get("start_reg"), v["end"], v.get("end_reg"), v["slack"]) for k, v in b["paths"].items()})
