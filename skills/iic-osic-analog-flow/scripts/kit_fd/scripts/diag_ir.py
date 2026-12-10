"""IR drop on supply nets at each transistor finger's source/drain (RCX netlist, servoed OP), grouped by
the extracted device cell. usage: diag_ir.py [rcx_sim.spice]"""
import re, subprocess, sys, tempfile
from collections import defaultdict
sys.path.insert(0, "/foss/designs/sky130_tele_ota/scripts")
import sims as S

f = sys.argv[1] if len(sys.argv) > 1 else "/foss/designs/sky130_tele_ota/pex/tele_ota_rcx_sim.spice"
sub = S.load_sub(f)
devs = re.findall(r"^(X\w+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(sky130_fd_pr__[np]fet_01v8(?:_lvt)?)\s.*?w=(\S+)\s+l=(\S+)",
                  sub, flags=re.M)
sup = lambda n: re.match(r"^(vdd|vss)(\.|$)", n)
nodes = sorted({d[k] for d in devs for k in (1, 3) if sup(d[k])})
net = S.head(sub) + S.servo(dac="") + ".control\nop\n" + \
      "\n".join(f"print v(xop.{n})" if "." in n else f"print v({n})" for n in nodes) + "\n" + \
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
        if sup(term):
            key = f"v(xop.{term})" if "." in term else f"v({term})"
            vv = v.get(key)
            base = S.VDD if term.startswith("vdd") else 0.0
            gate = d[2].split(".")[0]
            groups[(d[5][14:], d[6], d[7], gate)].append(
                (d[0], term, (vv - base) * 1e3 if vv is not None else None,
                 v.get(f"@m.xop.{d[0].lower()}.m{d[5]}[id]", 0) * 1e6))
for k, items in sorted(groups.items()):
    drops = [x[2] for x in items if x[2] is not None]
    cur = sum(abs(x[3]) for x in items)
    print(f"{k}: fingers={len(items)} sum|id|={cur:.1f}uA  drop mV min={min(drops):+.3f} max={max(drops):+.3f} "
          f"mean={sum(drops)/len(drops):+.3f}")
