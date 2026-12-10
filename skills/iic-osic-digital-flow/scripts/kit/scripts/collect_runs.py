#!/usr/bin/env python3
"""Table of the sign-off metrics of every LibreLane run of the project (iteration log).
Usage: collect_runs.py [out.json]"""
import json, os, sys, glob, re

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
runs = sorted(glob.glob(os.path.join(PROJ, "librelane", "runs", "*")),
              key=lambda p: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)])
cols = [("run", None), ("cells", "design__instance__count__stdcell"),
        ("area_um2", "design__instance__area__stdcell"), ("util", "design__instance__utilization__stdcell"),
        ("setup_ws", "timing__setup__ws"), ("setup_tns", "timing__setup__tns"), ("hold_ws", "timing__hold__ws"),
        ("slew_vio", "design__max_slew_violation__count"), ("fanout_vio", "design__max_fanout_violation__count"),
        ("cap_vio", "design__max_cap_violation__count"), ("diodes", None),
        ("drc_magic", "magic__drc_error__count"), ("drc_klayout", "klayout__drc_error__count"),
        ("lvs_err", "design__lvs_error__count"), ("antenna_nets", "antenna__violating__nets"),
        ("power_mW", "power__total")]
rows = []
for r in runs:
    mp = os.path.join(r, "final", "metrics.json")
    if not os.path.exists(mp):
        continue
    m = json.load(open(mp))
    rc = json.load(open(os.path.join(r, "resolved.json")))
    nl = os.path.join(r, "final", "nl", f"{rc['DESIGN_NAME']}.nl.v")
    row = {}
    for name, key in cols:
        if name == "run":
            row[name] = os.path.basename(r)
        elif name == "diodes":
            row[name] = open(nl).read().count("__diode_2 ") if os.path.exists(nl) else None
        else:
            v = m.get(key)
            row[name] = v * 1e3 if (name == "power_mW" and v is not None) else v
    row.update({"pnr_corners": rc.get("PNR_CORNERS"), "excluded": rc.get("EXTRA_EXCLUDED_CELLS"),
                "heuristic_diodes": rc.get("RUN_HEURISTIC_DIODE_INSERTION"), "period": rc.get("CLOCK_PERIOD")})
    rows.append(row)

def fmt(v):
    return (f"{v:.3f}" if abs(v) < 100 else f"{v:.0f}") if isinstance(v, float) else str(v)
names = [n for n, _ in cols]
print("| " + " | ".join(names) + " |\n|" + "---|" * len(names))
for row in rows:
    print("| " + " | ".join(fmt(row.get(n)) for n in names) + " |")
if len(sys.argv) > 1:
    json.dump(rows, open(sys.argv[1], "w"), indent=1)
    print("wrote", sys.argv[1])
