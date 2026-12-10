"""Compare DC operating points: schematic vs extracted netlist (unity-gain, VCM = 1.1 V)."""
import re, subprocess, sys, tempfile
sys.path.insert(0, "/foss/designs/sky130_fc_opamp/scripts")
import sims as S

def op(netfile, extra_nodes=()):
    sub = S.load_sub(netfile)
    devs = re.findall(r"^(X\w+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(sky130_fd_pr__[np]fet_01v8)", sub, flags=re.M)
    pars = ["vds", "vdsat", "id"]
    lines = []
    for d in devs:
        for p in pars:
            lines.append(f"print @m.xop.{d[0].lower()}.m{d[5]}[{p}]")
    net = S.head(sub) + "Vin inp 0 1.1\nXOP vdd vss inp out out ibias fc_opamp\n.control\nop\n" + \
          "\n".join(lines) + "\nprint v(out)\nprint i(Vdd)\n" + \
          "\n".join(f"print v(xop.{n})" for n in extra_nodes) + "\n.endc\n.end\n"
    wd = tempfile.mkdtemp(dir="/tmp")
    open(f"{wd}/t.spice", "w").write(net)
    log = subprocess.run(["ngspice", "-b", "t.spice"], cwd=wd, capture_output=True, text=True).stdout
    vals = {}
    for l in log.splitlines():
        m = re.match(r"^(\S+)\s*=\s*([-+0-9.eE]+)", l.strip())
        if m:
            vals[m.group(1).lower()] = float(m.group(2))
    return devs, vals, log

pre_devs, pre, _ = op("/foss/designs/sky130_fc_opamp/xschem/netlist/fc_opamp.spice",
                      ["fa", "fb", "vmir", "vbp", "vbpc", "vbnc", "tail", "na", "nb"])
print("PRE  v(out)=%.4f  Idd=%.2f uA" % (pre["v(out)"], -pre["i(vdd)"] * 1e6))
for n in ["fa", "fb", "vmir", "vbp", "vbpc", "vbnc", "tail", "na", "nb"]:
    print(f"   {n:5s} {pre.get(f'v(xop.{n})', float('nan')):.4f}")
post_devs, post, log = op(sys.argv[1])
print("POST v(out)=%.4f  Idd=%.2f uA" % (post.get("v(out)", float("nan")), -post.get("i(vdd)", 0) * 1e6))
print("post devices with Vds - Vdsat < 0.08 V:")
for d in post_devs:
    k = f"@m.xop.{d[0].lower()}.m{d[5]}"
    vds, vdsat, idd = post.get(k + "[vds]"), post.get(k + "[vdsat]"), post.get(k + "[id]")
    if vds is None:
        continue
    if abs(vds) - abs(vdsat) < 0.08:
        print(f"   {d[0]:5s} D={d[1]:14s} G={d[2]:14s} S={d[3]:14s} B={d[4]:10s} vds={vds:+.3f} vdsat={vdsat:+.3f} id={idd*1e6:+.2f}uA")
bulks = sorted({d[4] for d in post_devs})
print("bulk nodes used in extracted netlist:", bulks)
