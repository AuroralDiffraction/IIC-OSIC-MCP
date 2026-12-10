#!/usr/bin/env python3
"""Explain the timing / electrical-rule state of a LibreLane run in one screen.
Usage: diag_timing.py <run_dir> [corner]       (default corner: the worst setup corner)
Prints: per-corner summary, the worst setup and hold path (start/end mapped to RTL register
names, cell chain with the slowest stages), the cell types driving max-slew violations,
the drivers of fanout violations, and the resizer's hold-repair activity."""
import json, os, re, sys, glob

run = sys.argv[1]
def step(pat):
    c = sorted(glob.glob(os.path.join(run, pat)), key=lambda p: int(os.path.basename(p).split("-")[0]))
    return c[-1] if c else None

sta = step("*-openroad-stapostpnr")
if not sta:
    sys.exit("no post-PnR STA step in " + run)
design = json.load(open(os.path.join(run, "resolved.json")))["DESIGN_NAME"]
nlp = os.path.join(run, "final", "nl", f"{design}.nl.v")
nl = open(nlp).read() if os.path.exists(nlp) else ""

def inst_info(inst):
    m = re.search(r"(\S+) " + re.escape(inst) + r" \(((?:.|\n)*?)\);", nl)
    if not m:
        return None, {}
    pins = dict(re.findall(r"\.(\w+)\(([^()]*)\)", m.group(2)))
    return m.group(1), {k: v.strip() for k, v in pins.items()}

def reg_name(inst):
    cell, pins = inst_info(inst)
    if cell and "Q" in pins:
        return pins["Q"].lstrip("\\")
    return inst

corners = {}
for line in open(os.path.join(sta, "summary.rpt"), encoding="utf-8"):
    f = [x.strip() for x in line.split("│")]
    if len(f) >= 13 and re.match(r"(nom|min|max)_", f[1]):
        corners[f[1]] = dict(hold=float(f[2]), setup=float(f[7]), r2r=float(f[8]),
                             svio=int(f[10]), hvio=int(f[5]), slew=f[13] if len(f) > 13 else "?")
print(f"{'corner':22s} {'setup':>8s} {'r2r':>8s} {'hold':>8s} {'s_vio':>6s} {'h_vio':>6s} {'slew':>6s}")
for c, v in sorted(corners.items(), key=lambda kv: kv[1]["setup"]):
    print(f"{c:22s} {v['setup']:8.3f} {v['r2r']:8.3f} {v['hold']:8.3f} {v['svio']:6d} {v['hvio']:6d} {v['slew']:>6s}")
corner = sys.argv[2] if len(sys.argv) > 2 else min(corners, key=lambda c: corners[c]["setup"])

def show_path(rpt, label, corner):
    txt = open(rpt).read()
    blk = txt.split("Startpoint:")[1] if "Startpoint:" in txt else ""
    sp = re.search(r"^\s*(\S+)", blk).group(1)
    ep = re.search(r"Endpoint: (\S+)", txt).group(1)
    sl = re.search(r"([-\d.]+)\s+slack", txt).group(1)
    print(f"\n== worst {label} path @ {corner}: slack {sl} ns")
    print(f"   start {sp}" + (f"  (= {reg_name(sp)})" if sp.startswith("_") else ""))
    print(f"   end   {ep}" + (f"  (= {reg_name(ep)})" if ep.startswith("_") else ""))
    stages = []
    for line in blk.split("data arrival time")[0].splitlines():
        m = re.match(r"\s*(?:\d+\s+)?[\d.]+\s+[\d.]+\s+([\d.]+)\s+([\d.]+)\s+[\^v]\s+(\S+)/(\S+) \((\S+)\)", line)
        if m:
            stages.append((float(m.group(1)), m.group(3), m.group(5)))
    for d, inst, cell in sorted(stages, reverse=True)[:5]:
        print(f"   slow stage {d:6.3f} ns  {inst:16s} {cell}")
show_path(os.path.join(sta, corner, "max.rpt"), "setup", corner)
hc = min(corners, key=lambda c: corners[c]["hold"])
show_path(os.path.join(sta, hc, "min.rpt"), "hold", hc)

chk = open(os.path.join(sta, corner, "checks.rpt")).read()
viol = [l.split()[0] for l in chk.splitlines() if "VIOLATED" in l and "Fanout" not in l]
slew_pins = [v for v in viol if "/" in v and not v.startswith("ANTENNA")]
if slew_pins:
    drivers = {}
    for p in slew_pins:
        inst, pin = p.split("/")
        cell, pins = inst_info(inst)
        if cell and pin in ("X", "Y", "Q", "Q_N"):
            drivers[cell] = drivers.get(cell, 0) + 1
        elif cell:          # a sink: find its driver
            net = pins.get(pin)
            m = re.search(r"(\S+) (\S+) \((?:(?!\);).|\n)*?\.(?:X|Y|Q)\(" + re.escape(net or "@@") + r"\)", nl)
            if m:
                drivers[m.group(1)] = drivers.get(m.group(1), 0) + 1
    print(f"\n== {len(slew_pins)} max-slew violating pins @ {corner}; cell types driving them:")
    for c, n in sorted(drivers.items(), key=lambda kv: -kv[1])[:8]:
        print(f"   {n:4d}  {c}")
fan = re.findall(r"^(\S+)/X\s+\d+\s+(\d+)\s+-?\d+ \(VIOLATED\)", chk, re.M)
if fan:
    print(f"\n== fanout violations: {len(fan)} (driver, fanout); diodes on the net count as loads")
    for d, n in fan[:6]:
        print(f"   {d:24s} {n}")
rt = step("*-openroad-resizertimingpostcts")
if rt:
    log = open(glob.glob(os.path.join(rt, "*.log"))[0]).read()
    hb = re.findall(r"Inserted (\d+) hold buffers", log)
    print(f"\npost-CTS hold buffers inserted: {hb[0] if hb else 0}")
print(f"antenna diodes in final netlist: {nl.count('__diode_2 ')}")
