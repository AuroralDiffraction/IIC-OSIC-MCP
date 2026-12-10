#!/usr/bin/env python3
"""Print the sign-off metrics of a LibreLane run.
Usage: metrics.py <run_dir> [--json out.json]
Reads <run_dir>/final/metrics.json (LibreLane 2/3 naming, with fallbacks)."""
import json, sys, os, glob

run = sys.argv[1]
mpath = os.path.join(run, "final", "metrics.json")
if not os.path.exists(mpath):
    c = sorted(glob.glob(os.path.join(run, "*", "state_out.json")))
    if not c:
        sys.exit(f"no metrics in {run}")
    m = json.load(open(c[-1])).get("metrics", {})
else:
    m = json.load(open(mpath))

def g(*keys):
    for k in keys:
        if k in m:
            return m[k]
    return None

# corner-specific timing keys look like timing__setup__ws__corner:nom_tt_025C_1v80
def corners(prefix):
    return {k.split("corner:")[1]: v for k, v in m.items() if k.startswith(prefix + "__corner:")}

rows = [
    ("die area (um^2)",           g("design__die__area")),
    ("core area (um^2)",          g("design__core__area")),
    ("die bbox",                  g("design__die__bbox")),
    ("std cells (total)",         g("design__instance__count")),
    ("std cells (logic, no fill/tap)", g("design__instance__count__stdcell")),
    ("cell area (um^2)",          g("design__instance__area__stdcell", "design__instance__area")),
    ("core utilization",          g("design__instance__utilization__stdcell", "design__instance__utilization")),
    ("flip-flops (sequential)",   g("design__instance__count__class:sequential_cell")),
    ("setup WNS worst (ns)",      g("timing__setup__ws")),
    ("setup TNS (ns)",            g("timing__setup__tns")),
    ("hold WNS worst (ns)",       g("timing__hold__ws")),
    ("setup violations",          g("timing__setup_vio__count")),
    ("hold violations",           g("timing__hold_vio__count")),
    ("max slew violations",       g("design__max_slew_violation__count")),
    ("max cap violations",        g("design__max_cap_violation__count")),
    ("max fanout violations",     g("design__max_fanout_violation__count")),
    ("clock skew worst (ns)",     g("clock__skew__worst_setup")),
    ("power total (W)",           g("power__total")),
    ("power internal (W)",        g("power__internal__total")),
    ("power switching (W)",       g("power__switching__total")),
    ("power leakage (W)",         g("power__leakage__total")),
    ("wirelength (um)",           g("route__wirelength")),
    ("vias",                      g("route__vias")),
    ("route DRC errors",          g("route__drc_errors")),
    ("antenna violating nets",    g("antenna__violating__nets")),
    ("antenna violating pins",    g("antenna__violating__pins")),
    ("magic DRC errors",          g("magic__drc_error__count")),
    ("klayout DRC errors",        g("klayout__drc_error__count")),
    ("LVS errors",                g("design__lvs_error__count")),
    ("LVS device diff",           g("design__lvs_device_difference__count")),
    ("LVS net diff",              g("design__lvs_net_difference__count")),
    ("XOR differences",           g("design__xor_difference__count")),
    ("IR drop worst (V)",         g("design_powergrid__drop__worst__net:VPWR", "ir__drop__worst")),
]
for k, v in rows:
    print(f"{k:34s} {v}")
for pfx in ("timing__setup__ws", "timing__hold__ws"):
    cs = corners(pfx)
    if cs:
        print(f"-- {pfx} per corner --")
        for c, v in sorted(cs.items()):
            print(f"   {c:28s} {v:.3f}")
if "--json" in sys.argv:
    out = sys.argv[sys.argv.index("--json") + 1]
    json.dump({"summary": dict(rows), "setup_ws": corners("timing__setup__ws"),
               "hold_ws": corners("timing__hold__ws"), "all": m}, open(out, "w"), indent=1)
    print("wrote", out)
