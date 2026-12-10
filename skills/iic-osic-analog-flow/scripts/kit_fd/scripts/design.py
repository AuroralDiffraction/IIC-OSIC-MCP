#!/usr/bin/env python3
"""
sky130A fully differential telescopic-cascode OTA with continuous-time CMFB.

Signal path (NMOS input):
  M0        NMOS tail current source (gate vbn)
  M1/M2     NMOS input pair                    inp -> xa, inn -> xb
  M3/M4     NMOS cascodes (gate vbnc)          xa -> outn, xb -> outp
  M5/M6     PMOS cascodes (gate vbpc)          ya -> outn, yb -> outp
  M7A/M8A   PMOS current sources, fixed part   (gate vbp)
  M7B/M8B   PMOS current sources, CMFB part    (gate vcmfb)
CMFB (two NMOS differential pairs, Johns & Martin style):
  MC1/MC2   pair A: outp vs vocm, tail MC0A    MC3/MC4  pair B: outn vs vocm, tail MC0B
  MCD1      PMOS diode on the output-side drains (balances drain voltages)
  MCD2      PMOS diode on the vocm-side drains -> vcmfb (drives M7B/M8B)
Bias (external Iref = 10 uA into pin ibias):
  MB1  NMOS diode -> vbn (= ibias)
  MB2  sink into PMOS diode MB3 -> vbp
  MB4  sink into PMOS diode MB5 (narrow, long) -> vbpc
  MB6  PMOS source into the stacked NMOS diodes MB7 (top) + MB8 -> vbnc (two moderate-inversion
       VGS track the cascode VGS over temperature far better than one strongly inverted diode)
Convention: vod = v(outp) - v(outn) = +A * (v(inp) - v(inn)).
"""
import copy, json, os, re, subprocess, sys, tempfile
import numpy as np

PROJ = os.environ.get("PROJ", "/foss/designs/sky130_tele_ota")
LIB = "/foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice"
CELL = "tele_ota"
VDD, CL, IREF = 1.8, 2e-12, 10e-6
VICM = 0.9      # input common mode (ground referred: NMOS input + tail)


def vocm_for(vdd):
    """Output CM midway between the ground-referred NMOS limit and the VDD-referred PMOS limit."""
    return round(0.5 * vdd + 0.1, 4)


# ------------------------------------------------------------------ devices
# name: type, D, G, S, B
TOPO = {
    "M0":   ("n", "tail", "ibias", "vss",  "vss"),
    "M1":   ("n", "xa",   "inp",   "tail", "vss"),
    "M2":   ("n", "xb",   "inn",   "tail", "vss"),
    "M3":   ("n", "outn", "vbnc",  "xa",   "vss"),
    "M4":   ("n", "outp", "vbnc",  "xb",   "vss"),
    "M5":   ("p", "outn", "vbpc",  "ya",   "vdd"),
    "M6":   ("p", "outp", "vbpc",  "yb",   "vdd"),
    "M7A":  ("p", "ya",   "vbp",   "vdd",  "vdd"),
    "M8A":  ("p", "yb",   "vbp",   "vdd",  "vdd"),
    "M7B":  ("p", "ya",   "vcmfb", "vdd",  "vdd"),
    "M8B":  ("p", "yb",   "vcmfb", "vdd",  "vdd"),
    "MC0A": ("n", "cta",  "ibias", "vss",  "vss"),
    "MC0B": ("n", "ctb",  "ibias", "vss",  "vss"),
    "MC1":  ("n", "cmd",  "outp",  "cta",  "vss"),
    "MC2":  ("n", "vcmfb", "vocm", "cta",  "vss"),
    "MC3":  ("n", "cmd",  "outn",  "ctb",  "vss"),
    "MC4":  ("n", "vcmfb", "vocm", "ctb",  "vss"),
    "MCD1": ("p", "cmd",  "cmd",   "vdd",  "vdd"),
    "MCD2": ("p", "vcmfb", "vcmfb", "vdd", "vdd"),
    "MB1":  ("n", "ibias", "ibias", "vss", "vss"),
    "MB2":  ("n", "vbp",  "ibias", "vss",  "vss"),
    "MB3":  ("p", "vbp",  "vbp",   "vdd",  "vdd"),
    "MB4":  ("n", "vbpc", "ibias", "vss",  "vss"),
    "MB5":  ("p", "vbpc", "vbpc",  "vdd",  "vdd"),
    "MB6":  ("p", "vbnc", "vbp",   "vdd",  "vdd"),
    "MB7":  ("n", "vbnc", "vbnc",  "nb7",  "vss"),
    "MB8":  ("n", "nb7",  "nb7",   "vss",  "vss"),
}
PINS = ["vdd", "vss", "inp", "inn", "outp", "outn", "vocm", "ibias"]
LVT = {"MC1", "MC2", "MC3", "MC4"}   # CMFB sense pairs: nfet_01v8_lvt (headroom at low Vocm)


def model(m):
    return f"sky130_fd_pr__{TOPO[m][0]}fet_01v8" + ("_lvt" if m in LVT else "")


NODES = ["outp", "outn", "tail", "xa", "xb", "ya", "yb", "vcmfb", "cmd", "cta", "ctb",
         "ibias", "vbp", "vbpc", "vbnc", "nb7"]

# Baseline sizing (W total um, L um, nf). Units: NMOS bias unit 8/1 @10uA (tail = 14 units, 140 uA),
# PMOS unit 9/1 @10uA (M7A = 4 units fixed, M7B = 3 units CMFB-controlled, MCD = 1 unit).
BASE = {
    "M0":   dict(W=112, L=1.0, nf=14),
    "M1":   dict(W=64, L=1.0, nf=8),  "M2":   dict(W=64, L=1.0, nf=8),
    "M3":   dict(W=28, L=1.0, nf=4),  "M4":   dict(W=28, L=1.0, nf=4),
    "M5":   dict(W=84, L=1.0, nf=12), "M6":   dict(W=84, L=1.0, nf=12),
    "M7A":  dict(W=36, L=1.0, nf=4),  "M8A":  dict(W=36, L=1.0, nf=4),
    "M7B":  dict(W=27, L=1.0, nf=3),  "M8B":  dict(W=27, L=1.0, nf=3),
    "MC0A": dict(W=8, L=1.0, nf=1),   "MC0B": dict(W=8, L=1.0, nf=1),
    "MC1":  dict(W=1.4, L=2.0, nf=1), "MC2":  dict(W=1.4, L=2.0, nf=1),
    "MC3":  dict(W=1.4, L=2.0, nf=1), "MC4":  dict(W=1.4, L=2.0, nf=1),
    "MCD1": dict(W=9, L=1.0, nf=1),   "MCD2": dict(W=9, L=1.0, nf=1),
    "MB1":  dict(W=8, L=1.0, nf=1),   "MB2":  dict(W=8, L=1.0, nf=1),
    "MB4":  dict(W=8, L=1.0, nf=1),
    "MB3":  dict(W=9, L=1.0, nf=1),   "MB6":  dict(W=9, L=1.0, nf=1),
    "MB5":  dict(W=1, L=1.3, nf=1),   "MB7":  dict(W=16, L=1.0, nf=2),
    "MB8":  dict(W=8, L=1.0, nf=1),
}
# groups that share a channel length (W scales with L to keep current density)
GROUPS = {
    "Lin": ["M1", "M2"],
    "Lnb": ["M0", "MC0A", "MC0B", "MB1", "MB2", "MB4"],
    "Lnc": ["M3", "M4"],
    "Lpc": ["M5", "M6"],
    "Lps": ["M7A", "M8A", "MB3", "MB6"],          # fixed PMOS sources and their vbp mirror
    "Lpb": ["M7B", "M8B", "MCD1", "MCD2"],        # CMFB-controlled PMOS sources (vcmfb node)
    "Lcm": ["MC1", "MC2", "MC3", "MC4"],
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


OPT_L = {}
FINAL = scale(BASE, **OPT_L)
_fp = os.path.join(PROJ, "scripts", "final_sizing.json")
if os.path.exists(_fp):
    _j = json.load(open(_fp))
    if set(_j) == set(TOPO):
        FINAL = _j
    else:   # stale file from another topology: ignore it rather than fail with a KeyError
        print(f"design.py: ignoring {_fp} (devices differ from TOPO); delete or regenerate it", file=sys.stderr)


def geom(W, nf):
    """Same junction-geometry expressions as the sky130 xschem symbols."""
    wf = W / nf
    return dict(ad=int((nf + 1) / 2) * wf * 0.29, as_=int((nf + 2) / 2) * wf * 0.29,
                pd=2 * int((nf + 1) / 2) * (wf + 0.29), ps=2 * int((nf + 2) / 2) * (wf + 0.29),
                nrd=0.29 / W, nrs=0.29 / W)


def subckt(sz, name=CELL, cmbreak=False):
    """cmbreak: M7B/M8B gates go to an extra pin vcmg and vcmfb is exposed (CM loop-gain test)."""
    pins = PINS + (["vcmfb", "vcmg"] if cmbreak else [])
    out = [f".subckt {name} " + " ".join(pins)]
    for m, (t, d, g, s, b) in TOPO.items():
        if cmbreak and m in ("M7B", "M8B"):
            g = "vcmg"
        p = sz[m]
        gm = geom(p["W"], p["nf"])
        out.append(f"X{m} {d} {g} {s} {b} {model(m)} L={p['L']} W={p['W']} nf={p['nf']} "
                   f"ad={gm['ad']:.5g} as={gm['as_']:.5g} pd={gm['pd']:.5g} ps={gm['ps']:.5g} "
                   f"nrd={gm['nrd']:.5g} nrs={gm['nrs']:.5g} sa=0 sb=0 sd=0 mult=1 m=1")
    out.append(f".ends {name}")
    return "\n".join(out) + "\n"


def dev_path(m, inst="xop"):
    return f"@m.{inst}.x{m.lower()}.m{model(m)}"


# ------------------------------------------------------------------ simulation helpers
def ngspice(netlist, workdir=None, keep=None, timeout=900):
    workdir = workdir or tempfile.mkdtemp(prefix="tele_", dir="/tmp")
    fn = os.path.join(workdir, keep or "tb.spice")
    open(fn, "w").write(netlist)
    r = subprocess.run(["ngspice", "-b", fn], cwd=workdir, capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr, workdir


def parse_meas(log):
    vals = {}
    for line in log.splitlines():
        mm = re.match(r"^\s*([a-z_0-9]+)\s*=\s*([-+0-9.eE]+)", line)
        if mm:
            vals[mm.group(1)] = float(mm.group(2))
    return vals


def header(corner="tt", temp=27, vdd=VDD, sub=None, sz=None, extra="", lib=None, cmbreak=False):
    sub = sub if sub is not None else subckt(sz or FINAL, cmbreak=cmbreak)
    libline = f".lib {LIB} {corner}" if lib is None else lib
    return (f"* telescopic OTA testbench\n{libline}\n.param temp={temp}\n.temp {temp}\n"
            f"{sub}\n{extra}\n"
            f"Vdd vdd 0 {vdd}\nVss vss 0 0\nIref vdd ibias {IREF}\n")


# Open-loop differential drive with a DC servo: the differential input is driven by
# vx = vfb + vd, vfb = -(vod) low-passed with tau = 1e10 s. At DC the loop is closed (offset is
# servoed out, vod = Vos), at any AC frequency >= 1 Hz it is open by > 1e11.
SERVO = """Vcmi cmi 0 {vicm}
Ep inp cmi vx 0 0.5
En inn cmi vx 0 -0.5
Vd vx vfb dc 0 ac {acd}
Efb fbe 0 outn outp 1
Rfb fbe vfb 1e9
Cfb vfb 0 10
Vocm vocm 0 {vocm}
"""


def tb_ac(sz=None, corner="tt", temp=27, vdd=VDD, vicm=VICM, vocm=None, sub=None, cl=CL, xline=None):
    """Open-loop differential AC. Returns A0, GBW, PM, f3dB, output CM error, systematic Vos."""
    vocm = vocm_for(vdd) if vocm is None else vocm
    xl = xline or f"XOP vdd vss inp inn outp outn vocm ibias {CELL}"
    net = header(corner, temp, vdd, sub, sz) + SERVO.format(vicm=vicm, vocm=vocm, acd=1) + f"""
{xl}
CLp outp 0 {cl}
CLn outn 0 {cl}
.control
op
let vocm_err = (v(outp)+v(outn))/2 - v(vocm)
let vos = v(outp)-v(outn)
let idd = -i(vdd)
print vocm_err
print vos
print idd
ac dec 40 1 10e9
let vo = v(outp)-v(outn)
let gdb = db(vo)
let ph = 180/pi*cph(vo)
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
    return dict(A0=v.get("a0"), GBW=v.get("gbw"), PM=v.get("pm"), f3dB=v.get("f3db"),
                VOCM_ERR=v.get("vocm_err"), VOS=v.get("vos"), IDD=v.get("idd"), log=log)


def tb_cmloop(sz=None, corner="tt", temp=27, vdd=VDD, vicm=VICM, vocm=None, cl=CL):
    """CMFB loop gain with Middlebrook double injection at the vcmfb node (driver MCD2 -> M7B/M8B gates).
    T = (Tv*Ti - 1)/(Tv + Ti + 2), Tv = -v(x)/v(y), Ti = -i1/i2."""
    vocm = vocm_for(vdd) if vocm is None else vocm
    res = {}
    for mode in ("v", "i"):
        av, ai = (1, 0) if mode == "v" else (0, 1)
        net = header(corner, temp, vdd, None, sz, cmbreak=True) + SERVO.format(vicm=vicm, vocm=vocm, acd=0) + f"""
XOP vdd vss inp inn outp outn vocm ibias vcmfb vcmg {CELL}
Vmi vcmfb nn dc 0
Vtv vcmg nn dc 0 ac {av}
Iti 0 nn dc 0 ac {ai}
CLp outp 0 {cl}
CLn outn 0 {cl}
.control
ac dec 20 1 10e9
wrdata {{wd}}/cm_{mode}.txt v(vcmfb) v(vcmg) i(vmi) i(vtv)
.endc
.end
"""
        wd = tempfile.mkdtemp(prefix="tele_cm_", dir="/tmp")
        net = net.replace("{wd}", wd)
        log, _ = ngspice(net, workdir=wd)
        fn = os.path.join(wd, f"cm_{mode}.txt")
        if not os.path.exists(fn):
            return dict(log=log)
        # complex data: wrdata writes x, re, im per vector
        d = np.loadtxt(fn)
        f = d[:, 0]
        cols = [d[:, 1 + 3 * k] + 1j * d[:, 2 + 3 * k] for k in range(4)]
        res[mode] = (f, cols)
    f, (vx, vy, _, _) = res["v"]
    _, (_, _, i1, ivt) = res["i"]
    Tv = -vx / vy
    i2 = -ivt
    Ti = -i1 / i2
    T = (Tv * Ti - 1) / (Tv + Ti + 2)
    mag = 20 * np.log10(np.abs(T))
    ph = np.unwrap(np.angle(T)) * 180 / np.pi
    out = dict(T0=float(mag[np.argmin(np.abs(f - 10))]))
    k = np.where((mag[:-1] > 0) & (mag[1:] <= 0))[0]
    if len(k):
        k = k[0]
        a = mag[k] / (mag[k] - mag[k + 1])
        out["UGB"] = float(10 ** (np.log10(f[k]) + a * (np.log10(f[k + 1]) - np.log10(f[k]))))
        p = ph[k] + a * (ph[k + 1] - ph[k])
        out["PM"] = float(180 + p)
    out["f"] = f
    out["T"] = T
    return out


def tb_op(sz=None, corner="tt", temp=27, vdd=VDD, vicm=VICM, vocm=None, sub=None):
    """DC operating point with the differential servo; per-device id, vgs, vds, vdsat, gm, gds."""
    vocm = vocm_for(vdd) if vocm is None else vocm
    pars = ["id", "vgs", "vds", "vdsat", "vth", "gm", "gds"]
    saves = " ".join(f"{dev_path(m)}[{p}]" for m in TOPO for p in pars)
    prints = "\n".join(f"print {dev_path(m)}[{p}]" for m in TOPO for p in pars)
    nprint = "\n".join(f"print v(xop.{n})" if n not in ("outp", "outn", "ibias") else f"print v({n})"
                       for n in NODES)
    net = header(corner, temp, vdd, sub, sz) + SERVO.format(vicm=vicm, vocm=vocm, acd=0) + f"""
XOP vdd vss inp inn outp outn vocm ibias {CELL}
.save all {saves}
.control
op
{nprint}
print v(inp)
print i(Vdd)
{prints}
.endc
.end
"""
    log, _ = ngspice(net)
    res = {}
    for line in log.splitlines():
        mm = re.match(r"^@m\.xop\.x(\w+)\.msky130_fd_pr__[np]fet_01v8(?:_lvt)?\[(\w+)\]\s*=\s*([-+0-9.eE]+)", line.strip())
        if mm:
            res.setdefault(mm.group(1).upper(), {})[mm.group(2)] = float(mm.group(3))
        mm = re.match(r"^(v\((?:xop\.)?(\w+)\)|i\(vdd\))\s*=\s*([-+0-9.eE]+)", line.strip())
        if mm:
            key = f"v({mm.group(2)})" if mm.group(2) else mm.group(1)
            res[key] = float(mm.group(3))
    return res, log


def margins(res):
    return {m: abs(res[m]["vds"]) - abs(res[m]["vdsat"]) for m in TOPO if m in res}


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
    print("  " + "  ".join(f"{k}={res[k]:.4f}" for k in [f"v({n})" for n in NODES] + ["v(inp)", "i(vdd)"]
                           if k in res))


def corner_check(sz, cases=(("tt", 27, 1.8), ("ss", 125, 1.62), ("ff", -40, 1.98), ("ss", -40, 1.62),
                            ("ff", 125, 1.98), ("sf", 27, 1.8), ("fs", 27, 1.8))):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(len(cases)) as ex:
        ops = list(ex.map(_op_only, [(sz, c, t, v) for c, t, v in cases]))
        acs = list(ex.map(_ac_only, [(sz, c, t, v) for c, t, v in cases]))
    for (c, t, v), r, a in zip(cases, ops, acs):
        mg = margins(r)
        worst = sorted(mg.items(), key=lambda kv: kv[1])[:4]
        print(f"{c} {t:4d}C {v:.2f}V  A0={a['A0']} GBW={a['GBW'] and a['GBW']/1e6:.4} PM={a['PM']} "
              f"cmerr={a['VOCM_ERR']}  worst: " + ", ".join(f"{m}:{x:.3f}" for m, x in worst))


def _op_only(args):
    sz, c, t, v = args
    return tb_op(sz, c, t, v)[0]


def _ac_only(args):
    sz, c, t, v = args
    r = tb_ac(sz, c, t, v)
    r.pop("log")
    return r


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
    elif cmd == "cm":
        r = tb_cmloop(sz)
        print({k: v for k, v in r.items() if k not in ("f", "T", "log")})
        if "log" in r:
            print(r["log"][-3000:])
    elif cmd == "corners":
        corner_check(sz)
    elif cmd == "subckt":
        print(subckt(sz))
