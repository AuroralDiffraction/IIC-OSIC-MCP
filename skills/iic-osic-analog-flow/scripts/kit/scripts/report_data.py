"""Collect everything the report needs into report/data/ (small text/JSON files)."""
import json, os, re, sys
import numpy as np
sys.path.insert(0, "/foss/designs/sky130_fc_opamp/scripts")
import design as D, sims as S

P = D.PROJ
OUT = f"{P}/report/data"
os.makedirs(OUT, exist_ok=True)

# baseline (pre-optimization) AC for comparison
bd = f"{P}/sim/pre/baseline"; os.makedirs(bd, exist_ok=True)
base_sub = D.subckt(D.BASE)
rb = S.t_ac(base_sub, bd)
# final OP table (schematic netlist, tt, 27 C, unity-gain at VCM = 1.1 V)
r, _ = D.tb_op(D.FINAL, vcm=1.1)
op = {m: {k: r[m][k] for k in ("id", "vgs", "vds", "vdsat", "vth", "gm", "gds")} for m in D.TOPO}
nodes = {k: v for k, v in r.items() if k.startswith(("v(", "i("))}
json.dump(dict(baseline=dict(A0=rb["A0"], GBW=rb["GBW"], PM=rb["PM"], IDD=rb["IDD"]),
               op=op, nodes=nodes, final=D.FINAL, base=D.BASE, topo=D.TOPO, opt_L=D.OPT_L),
          open(f"{OUT}/design.json", "w"), indent=1)
print("baseline", rb["A0"], rb["GBW"], rb["PM"])
