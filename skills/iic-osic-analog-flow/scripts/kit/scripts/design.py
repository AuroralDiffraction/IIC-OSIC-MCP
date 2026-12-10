#!/usr/bin/env python3
"""
sky130A single-stage folded-cascode op amp: sizing, netlist generation, simulation.

Topology (NMOS input, single-ended output, wide-swing cascode mirror load):
  M1/M2  NMOS input pair            M0   NMOS tail current source
  M3/M4  PMOS folding current srcs  M5/M6 PMOS cascodes
  M7/M8  NMOS cascodes              M9/M10 NMOS wide-swing mirror
Bias (external Iref = 10 uA into pin ibias):
  MB1  NMOS diode -> vbn             MB2  sink for the vbp reference
  MB3/MB3C wide-swing PMOS reference -> vbp
  MB4  sink for the vbpc diode MB5 -> vbpc
  MB6/MB6C PMOS source into NMOS diode MB7 -> vbnc
"""
import copy, json, os, re, subprocess, sys, tempfile
import numpy as np

PROJ = os.environ.get("PROJ", "/foss/designs/sky130_fc_opamp")
LIB = "/foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice"
VDD, CL, IREF = 1.8, 2e-12, 10e-6
VCM = 1.1

# ------------------------------------------------------------------ devices
# name: type, D, G, S, B
TOPO = {
    "M1":   ("n", "fa",   "inp",  "tail", "vss"),
    "M2":   ("n", "fb",   "inn",  "tail", "vss"),
    "M0":   ("n", "tail", "ibias", "vss",  "vss"),
    "M3":   ("p", "fa",   "vbp",  "vdd",  "vdd"),
    "M4":   ("p", "fb",   "vbp",  "vdd",  "vdd"),
    "M5":   ("p", "vmir", "vbpc", "fa",   "vdd"),
    "M6":   ("p", "out",  "vbpc", "fb",   "vdd"),
    "M7":   ("n", "vmir", "vbnc", "na",   "vss"),
    "M8":   ("n", "out",  "vbnc", "nb",   "vss"),
    "M9":   ("n", "na",   "vmir", "vss",  "vss"),
    "M10":  ("n", "nb",   "vmir", "vss",  "vss"),
    "MB1":  ("n", "ibias", "ibias", "vss", "vss"),
    "MB2":  ("n", "vbp",  "ibias", "vss",  "vss"),
    "MB3":  ("p", "pb1",  "vbp",  "vdd",  "vdd"),
    "MB3C": ("p", "vbp",  "vbpc", "pb1",  "vdd"),
    "MB4":  ("n", "vbpc", "ibias", "vss",  "vss"),
    "MB5":  ("p", "vbpc", "vbpc", "vdd",  "vdd"),
    "MB6":  ("p", "pb2",  "vbp",  "vdd",  "vdd"),
    "MB6C": ("p", "vbnc", "vbpc", "pb2",  "vdd"),
    "MB7":  ("n", "vbnc", "vbnc", "vss",  "vss"),
}
PINS = ["vdd", "vss", "inp", "inn", "out", "ibias"]

# Baseline sizing (W total in um, L in um, nf fingers). Unit currents:
#   NMOS bias unit 2u/1u @10uA, tail = 8 units (80uA); PMOS source unit 5u/1u @10uA,
#   M3/M4 = 9 units (90uA) -> 50uA in each cascode branch.
BASE = {
    "M1":  dict(W=16, L=0.5, nf=4),  "M2":  dict(W=16, L=0.5, nf=4),
    "M0":  dict(W=32, L=1.0, nf=8),
    "M3":  dict(W=72, L=1.0, nf=9),  "M4":  dict(W=72, L=1.0, nf=9),
    "M5":  dict(W=40, L=0.5, nf=8),  "M6":  dict(W=40, L=0.5, nf=8),
    "M7":  dict(W=10, L=0.5, nf=2),  "M8":  dict(W=10, L=0.5, nf=2),
    "M9":  dict(W=20, L=1.0, nf=4),  "M10": dict(W=20, L=1.0, nf=4),
    "MB1": dict(W=4, L=1.0, nf=1),   "MB2": dict(W=4, L=1.0, nf=1),
    "MB4": dict(W=4, L=1.0, nf=1),
    "MB3": dict(W=8, L=1.0, nf=1),   "MB6": dict(W=8, L=1.0, nf=1),
    "MB3C": dict(W=8, L=0.5, nf=1),  "MB6C": dict(W=8, L=0.5, nf=1),
    "MB5": dict(W=1, L=1.0, nf=1),   "MB7": dict(W=1, L=3, nf=1),
}
# groups that share a channel length (W scales with L to keep current density)
GROUPS = {
    "Lin":  ["M1", "M2"],
    "Lnb":  ["M0", "MB1", "MB2", "MB4"],
    "Lps":  ["M3", "M4", "MB3", "MB6"],
    "Lpc":  ["M5", "M6", "MB3C", "MB6C"],
    "Lnc":  ["M7", "M8"],
    "Lnm":  ["M9", "M10"],
}


def scale(base, **Ls):
    """Return a sizing dict with group channel lengths changed, W scaled with L."""
    s = copy.deepcopy(base)
    for g, L in Ls.items():
        if g not in GROUPS:
            continue
        for m in GROUPS[g]:
            r = L / base[m]["L"]
            s[m]["L"] = round(L, 3)
            s[m]["W"] = round(base[m]["W"] * r, 3)
    return s

# ------------------------------------------------------------------ optimized design
# Chosen from the combined L search (sim/pre/opt/combined.json): knee of gain vs area.
OPT_L = dict(Lin=1.0, Lps=1.5, Lpc=1.0, Lnc=1.0, Lnm=1.0, Lnb=1.0)
FINAL = scale(BASE, **OPT_L)
# finger counts chosen so mirrored devices are built from identical unit fingers
for _m, _nf in dict(M1=4, M2=4, M0=8, M3=9, M4=9, MB3=1, MB6=1, M5=10, M6=10, MB3C=2, MB6C=2,
                    M7=4, M8=4, M9=4, M10=4, MB1=1, MB2=1, MB4=1, MB5=1, MB7=1).items():
    FINAL[_m]["nf"] = _nf
FINAL["MB5"]["L"] = 1.25   # vbpc diode: balances M3 vs MB4 headroom across corners


def geom(W, nf):
    """Same junction-geometry expressions as the sky130 xschem symbols."""
    wf = W / nf
    return dict(ad=int((nf + 1) / 2) * wf * 0.29, as_=int((nf + 2) / 2) * wf * 0.29,
                pd=2 * int((nf + 1) / 2) * (wf + 0.29), ps=2 * int((nf + 2) / 2) * (wf + 0.29),
                nrd=0.29 / W, nrs=0.29 / W)


def subckt(sz, name="fc_opamp"):
    out = [f".subckt {name} " + " ".join(PINS)]
    for m, (t, d, g, s, b) in TOPO.items():
        p = sz[m]
        gm = geom(p["W"], p["nf"])
        out.append(f"X{m} {d} {g} {s} {b} sky130_fd_pr__{t}fet_01v8 L={p['L']} W={p['W']} nf={p['nf']} "
                   f"ad={gm['ad']:.5g} as={gm['as_']:.5g} pd={gm['pd']:.5g} ps={gm['ps']:.5g} "
                   f"nrd={gm['nrd']:.5g} nrs={gm['nrs']:.5g} sa=0 sb=0 sd=0 mult=1 m=1")
    out.append(f".ends {name}")
    return "\n".join(out) + "\n"


def dev_path(m, inst="xop"):
    t = TOPO[m][0]
    return f"@m.{inst}.x{m.lower()}.msky130_fd_pr__{t}fet_01v8"


# ------------------------------------------------------------------ simulation helpers
def ngspice(netlist, workdir=None, keep=None):
    workdir = workdir or tempfile.mkdtemp(prefix="fc_", dir="/tmp")
    fn = os.path.join(workdir, keep or "tb.spice")
    open(fn, "w").write(netlist)
    r = subprocess.run(["ngspice", "-b", fn], cwd=workdir, capture_output=True, text=True, timeout=900)
    return r.stdout + r.stderr, workdir


def parse_meas(log):
    vals = {}
    for line in log.splitlines():
        mm = re.match(r"^\s*([a-z_0-9]+)\s*=\s*([-+0-9.eE]+)", line)
        if mm:
            vals[mm.group(1)] = float(mm.group(2))
    return vals


def header(corner="tt", temp=27, vdd=VDD, sub=None, sz=None, extra=""):
    sub = sub if sub is not None else subckt(sz or BASE)
    return (f"* folded cascode testbench\n.lib {LIB} {corner}\n.param temp={temp}\n.temp {temp}\n"
            f"{sub}\n{extra}\n"
            f"Vdd vdd 0 {vdd}\nVss vss 0 0\nIref vdd ibias {IREF}\n")


def tb_ac(sz=None, corner="tt", temp=27, vdd=VDD, vcm=VCM, sub=None, cl=CL, xline=None):
    """Open-loop AC via DC feedback through a huge inductor. Returns metrics dict."""
    xl = xline or "XOP vdd vss inp inn out ibias fc_opamp"
    net = header(corner, temp, vdd, sub, sz) + f"""
Vcm cm 0 {vcm}
Vin inp cm dc 0 ac 1
{xl}
Lfb out inn 1e9
Cfb inn 0 10
CL out 0 {cl}
.control
op
let vout_dc = v(out)
print vout_dc
ac dec 40 1 10e9
let gdb = vdb(out)
let ph = 180/pi*cph(out)
meas ac a0 find gdb at=10
meas ac gbw when gdb=0 fall=1
meas ac phgbw find ph when gdb=0 fall=1
let pm = 180 + phgbw
print pm
meas ac f3db when gdb=a0-3 fall=1
.endc
.end
"""
    log, _ = ngspice(net)
    v = parse_meas(log)
    # vout_dc / pm printed as "name = value"
    return dict(A0=v.get("a0"), GBW=v.get("gbw"), PM=v.get("pm"), f3dB=v.get("f3db"),
                VOUT=v.get("vout_dc"), log=log)


def tb_op(sz=None, corner="tt", temp=27, vdd=VDD, vcm=VCM, sub=None):
    """Unity-gain DC operating point; prints per-device id, vgs, vds, vdsat, gm, gds."""
    pars = ["id", "vgs", "vds", "vdsat", "vth", "gm", "gds"]
    saves = " ".join(f"{dev_path(m)}[{p}]" for m in TOPO for p in pars)
    prints = "\n".join(f"print {dev_path(m)}[{p}]" for m in TOPO for p in pars)
    net = header(corner, temp, vdd, sub, sz) + f"""
Vcm inp 0 {vcm}
XOP vdd vss inp out out ibias fc_opamp
.save all {saves}
.control
op
print v(out)
print v(xop.fa)
print v(xop.fb)
print v(xop.tail)
print v(xop.vmir)
print v(xop.na)
print v(xop.nb)
print v(ibias)
print v(xop.vbp)
print v(xop.vbpc)
print v(xop.vbnc)
print i(Vdd)
{prints}
.endc
.end
"""
    log, _ = ngspice(net)
    res = {}
    for line in log.splitlines():
        mm = re.match(r"^@m\.xop\.x(\w+)\.msky130_fd_pr__[np]fet_01v8\[(\w+)\]\s*=\s*([-+0-9.eE]+)", line.strip())
        if mm:
            res.setdefault(mm.group(1).upper(), {})[mm.group(2)] = float(mm.group(3))
        mm = re.match(r"^(v\((?:xop\.)?(\w+)\)|i\(vdd\))\s*=\s*([-+0-9.eE]+)", line.strip())
        if mm:
            key = f"v({mm.group(2)})" if mm.group(2) else mm.group(1)
            res[key] = float(mm.group(3))
    return res, log


def print_op(res):
    print(f"{'dev':5s} {'Id(uA)':>8s} {'Vgs':>7s} {'Vds':>7s} {'Vdsat':>7s} {'Vth':>6s} "
          f"{'Vds-Vdsat':>9s} {'gm(uS)':>8s} {'gm/Id':>6s} {'gm/gds':>7s}")
    for m in TOPO:
        d = res.get(m.upper())
        if not d:
            print(m, "missing"); continue
        idd = abs(d["id"])
        print(f"{m:5s} {idd*1e6:8.2f} {abs(d['vgs']):7.3f} {abs(d['vds']):7.3f} {abs(d['vdsat']):7.3f} "
              f"{abs(d['vth']):6.3f} {abs(d['vds'])-abs(d['vdsat']):9.3f} {d['gm']*1e6:8.1f} "
              f"{d['gm']/max(idd,1e-12):6.1f} {d['gm']/max(d['gds'],1e-15):7.1f}")
    for k in ["v(out)", "v(fa)", "v(fb)", "v(tail)", "v(vmir)", "v(na)", "v(nb)", "v(ibias)",
              "v(vbp)", "v(vbpc)", "v(vbnc)", "i(vdd)"]:
        if k in res:
            print(f"  {k:8s} = {res[k]:.4f}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "ac"
    sz = FINAL
    if len(sys.argv) > 2 and sys.argv[2] == "base":
        sz = BASE
    elif len(sys.argv) > 2:
        sz = json.load(open(sys.argv[2]))
    if cmd == "op":
        r, log = tb_op(sz)
        if not r:
            print(log[-3000:])
        print_op(r)
    elif cmd == "ac":
        r = tb_ac(sz)
        if r["A0"] is None:
            print(r["log"][-3000:])
        print({k: v for k, v in r.items() if k != "log"})
    elif cmd == "subckt":
        print(subckt(sz))
