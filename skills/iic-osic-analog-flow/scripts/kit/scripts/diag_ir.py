"""IR drop on supply nets at each transistor finger's source (RCX netlist, unity-gain OP)."""
import re, subprocess, sys, tempfile
from collections import defaultdict
sys.path.insert(0, "/foss/designs/sky130_fc_opamp/scripts")
import sims as S

f = sys.argv[1] if len(sys.argv) > 1 else "/foss/designs/sky130_fc_opamp/pex/fc_opamp_rcx_sim.spice"
sub = S.load_sub(f)
devs = re.findall(r"^(X\w+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(sky130_fd_pr__[np]fet_01v8)\s.*?w=(\S+)\s+l=(\S+)", sub, flags=re.M)
nodes = sorted({d[3] for d in devs if re.match(r"^(vdd|vss)\.", d[3])} | {d[1] for d in devs if re.match(r"^(vdd|vss)\.", d[1])})
net = S.head(sub) + "Vin inp 0 1.1\nXOP vdd vss inp out out ibias fc_opamp\n.control\nop\n" + \
      "\n".join(f"print v(xop.{n})" for n in nodes) + "\n" + \
      "\n".join(f"print @m.xop.{d[0].lower()}.m{d[5]}[id]" for d in devs) + "\n.endc\n.end\n"
wd = tempfile.mkdtemp(dir="/tmp"); open(f"{wd}/t.spice", "w").write(net)
log = subprocess.run(["ngspice", "-b", "t.spice"], cwd=wd, capture_output=True, text=True).stdout
v = {}
for l in log.splitlines():
    m = re.match(r"^(\S+)\s*=\s*([-+0-9.eE]+)", l.strip())
    if m:
        v[m.group(1).lower()] = float(m.group(2))
groups = defaultdict(list)
for d in devs:
    for term in (d[1], d[3]):
        if re.match(r"^(vdd|vss)\.", term):
            vv = v.get(f"v(xop.{term})")
            base = 1.8 if term.startswith("vdd") else 0.0
            groups[(d[5][14:18], d[6], d[7], d[2].split(".")[0])].append((d[0], term, (vv - base) * 1e3 if vv is not None else None,
                                                     v.get(f"@m.xop.{d[0].lower()}.m{d[5]}[id]", 0) * 1e6))
for k, items in sorted(groups.items()):
    drops = [x[2] for x in items if x[2] is not None]
    print(f"{k}: n={len(items)}  drop mV min={min(drops):+.3f} max={max(drops):+.3f}")
    for it in items:
        print(f"     {it[0]:5s} {it[1]:9s} {it[2]:+.3f} mV  id={it[3]:+.2f} uA")
