#!/usr/bin/env python3
"""
Characterization suite for the folded-cascode op amp. Runs on any netlist that
defines  .subckt fc_opamp vdd vss inp inn out ibias  (schematic or extracted).

usage: python3 sims.py <netlist.spice> <outdir> [quick]
writes <outdir>/metrics.json and raw data files (*.txt) for plotting.
"""
import json, os, re, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np

LIBDIR = "/foss/pdks/sky130A/libs.tech/ngspice"
LIB = f"{LIBDIR}/sky130.lib.spice"
VDD, CL, IREF, VCM = 1.8, 2e-12, 10e-6, 1.1
HERE = os.path.dirname(os.path.abspath(__file__))
MCLIB = os.path.join(HERE, "tt_mm.lib.spice")


def load_sub(path):
    s = open(path).read()
    s = re.sub(r"^\*\*\.subckt", ".subckt", s, flags=re.M)
    s = re.sub(r"^\*\*\.ends", ".ends", s, flags=re.M)
    s = re.sub(r"^\.end\s*$", "", s, flags=re.M)
    return s


def run(net, outdir, name):
    wd = tempfile.mkdtemp(prefix=name + "_", dir="/tmp")
    open(f"{wd}/tb.spice", "w").write(net.replace("@OUT@", outdir))
    r = subprocess.run(["ngspice", "-b", "tb.spice"], cwd=wd, capture_output=True, text=True, timeout=1200)
    log = r.stdout + r.stderr
    open(f"{outdir}/{name}.log", "w").write(log)
    vals = {}
    for line in log.splitlines():
        m = re.match(r"^\s*([a-z_0-9]+)\s*=\s*([-+0-9.eE]+)", line)
        if m:
            vals[m.group(1)] = float(m.group(2))
    return vals


def head(sub, corner="tt", temp=27, vdd=VDD, lib=LIB, seed=None):
    opt = f".option seed={seed}\n" if seed is not None else ""
    return (f"* tb\n.lib {lib} {corner}\n.temp {temp}\n{opt}{sub}\n"
            f"Vdd vdd 0 {vdd}\nVss vss 0 0\nIref vdd ibias {IREF}\n")


OL = """Vcm cm 0 {vcm} {cmac}
Vin inp cm dc 0 {difac}
XOP vdd vss inp inn out ibias fc_opamp
Lfb out inn 1e9
Cfb inn {cfbn} 10
CL out 0 {cl}
"""


def t_ac(sub, outdir, corner="tt", temp=27, vdd=VDD, tag="ac", cl=CL, save=True, vcm=None):
    vcm = VCM if vcm is None else vcm
    net = head(sub, corner, temp, vdd) + OL.format(vcm=vcm, cmac="", difac="ac 1", cfbn="0", cl=cl) + f"""
.control
op
let idd = -i(Vdd)
print idd
let vout_op = v(out)
print vout_op
ac dec 40 1 10e9
let gdb = vdb(out)
let ph = 180/pi*cph(out)
meas ac a0 find gdb at=10
meas ac gbw when gdb=0 fall=1
meas ac phgbw find ph when gdb=0 fall=1
let pm = 180 + phgbw
print pm
meas ac f3db when gdb=a0-3 fall=1
meas ac gm10 when gdb=-10 fall=1
meas ac ph180 when ph=-180 fall=1
{"wrdata @OUT@/" + tag + ".txt gdb ph" if save else ""}
.endc
.end
"""
    v = run(net, outdir, tag)
    gmargin = None
    return dict(A0=v.get("a0"), GBW=v.get("gbw"), PM=v.get("pm"), f3dB=v.get("f3db"),
                IDD=v.get("idd"), VOUT=v.get("vout_op"), P=v.get("idd", 0) * vdd)


def t_rej(sub, outdir):
    """CMRR and PSRR (+/-) versus frequency, open loop."""
    res = {}
    cases = {
        "ad":  dict(cmac="", difac="ac 1", cfbn="0", vddac="", vssac=""),
        "acm": dict(cmac="ac 1", difac="", cfbn="cm", vddac="", vssac=""),
        "add": dict(cmac="", difac="", cfbn="0", vddac="ac 1", vssac=""),
        "ass": dict(cmac="", difac="", cfbn="0", vddac="", vssac="ac 1"),
    }
    for k, c in cases.items():
        net = (f"* tb\n.lib {LIB} tt\n.temp 27\n{sub}\nVdd vdd 0 {VDD} {c['vddac']}\n"
               f"Vss vss 0 0 {c['vssac']}\nIref vdd ibias {IREF}\n"
               + OL.format(vcm=VCM, cmac=c["cmac"], difac=c["difac"], cfbn=c["cfbn"], cl=CL) + f"""
.control
ac dec 20 1 1e9
let g = vdb(out)
meas ac g10 find g at=10
wrdata @OUT@/rej_{k}.txt g
.endc
.end
""")
        res[k] = run(net, outdir, f"rej_{k}").get("g10")
    return dict(CMRR=res["ad"] - res["acm"], PSRRp=res["ad"] - res["add"], PSRRn=res["ad"] - res["ass"],
                Ad_dB=res["ad"], Acm_dB=res["acm"], Add_dB=res["add"], Ass_dB=res["ass"])


def t_swing(sub, outdir):
    """Open-loop DC transfer around VCM: output range with gain >= A0/2."""
    net = head(sub) + f"""Vcm inn 0 {VCM}
Vd inp inn 0
XOP vdd vss inp inn out ibias fc_opamp
.control
dc Vd -0.02 0.02 20u
wrdata @OUT@/swing.txt v(out)
.endc
.end
"""
    run(net, outdir, "swing")
    d = np.loadtxt(f"{outdir}/swing.txt")
    vd, vo = d[:, 0], d[:, 1]
    g = np.gradient(vo, vd)
    gmax = g.max()
    ok = np.where(g >= 0.5 * gmax)[0]
    i0 = np.argmin(np.abs(vo - VCM))
    ok60 = np.where(g >= 1000)[0]
    return dict(SWING_LO=float(vo[ok].min()), SWING_HI=float(vo[ok].max()), VOS_SYS=float(vd[i0]),
                SWING60_LO=float(vo[ok60].min()), SWING60_HI=float(vo[ok60].max()), GAIN_DC=float(gmax))


def t_icmr(sub, outdir):
    """Unity-gain buffer input sweep: input range where buffer gain >= 0.99."""
    net = head(sub) + """Vin inp 0 1.1
XOP vdd vss inp out out ibias fc_opamp
.control
dc Vin 0 1.8 2m
wrdata @OUT@/icmr.txt v(out)
.endc
.end
"""
    run(net, outdir, "icmr")
    d = np.loadtxt(f"{outdir}/icmr.txt")
    vi, vo = d[:, 0], d[:, 1]
    g = np.gradient(vo, vi)
    ok = vi[(g >= 0.99) & (np.abs(vo - vi) < 0.01)]
    return dict(ICMR_LO=float(ok.min()), ICMR_HI=float(ok.max()))


def t_tran(sub, outdir):
    out = {}
    # small step: 100 mV
    net = head(sub) + """Vin inp 0 pulse(1.05 1.15 20n 0.1n 0.1n 400n 1u)
XOP vdd vss inp out out ibias fc_opamp
CL out 0 2p
.control
tran 10p 900n
wrdata @OUT@/tran_small.txt v(out) v(inp)
.endc
.end
"""
    run(net, outdir, "tran_small")
    d = np.loadtxt(f"{outdir}/tran_small.txt")
    t, vo = d[:, 0], d[:, 1]
    for edge, t0, t1 in (("rise", 20e-9, 420e-9), ("fall", 420.1e-9, 820e-9)):
        m = (t >= t0) & (t <= t1)
        tt, vv = t[m], vo[m]
        vinit, vfin = vv[0], vv[-1]
        step = vfin - vinit
        os_ = (np.max(vv) - vfin) / step * 100 if step > 0 else (vfin - np.min(vv)) / -step * 100
        res = {}
        for tol in (0.01, 0.001):
            outside = np.where(np.abs(vv - vfin) > tol * abs(step))[0]
            res[tol] = tt[outside[-1]] - t0 if len(outside) else 0.0
        out[f"OS_{edge}"] = float(max(os_, 0))
        out[f"TS1_{edge}"] = float(res[0.01]); out[f"TS01_{edge}"] = float(res[0.001])
    # large step: 0.95 -> 1.45 V
    net = head(sub) + """Vin inp 0 pulse(0.95 1.45 20n 0.1n 0.1n 400n 1u)
XOP vdd vss inp out out ibias fc_opamp
CL out 0 2p
.control
tran 10p 900n
wrdata @OUT@/tran_large.txt v(out) v(inp)
meas tran sr_r deriv v(out) when v(out)=1.2 rise=1
meas tran sr_f deriv v(out) when v(out)=1.2 fall=1
.endc
.end
"""
    run(net, outdir, "tran_large")
    d = np.loadtxt(f"{outdir}/tran_large.txt")
    t, vo = d[:, 0], d[:, 1]
    for edge, t0, t1 in (("rise", 20e-9, 420e-9), ("fall", 420.1e-9, 820e-9)):
        m = (t >= t0) & (t <= t1)
        tt, vv = t[m], vo[m]
        lo, hi = vv[0] + 0.1 * (vv[-1] - vv[0]), vv[0] + 0.9 * (vv[-1] - vv[0])
        a = tt[np.argmax((vv >= lo) if edge == "rise" else (vv <= lo))]
        b = tt[np.argmax((vv >= hi) if edge == "rise" else (vv <= hi))]
        out[f"SR_{edge}"] = float(abs(hi - lo) / (b - a) / 1e6)   # V/us
        outside = np.where(np.abs(vv - vv[-1]) > 0.001 * abs(vv[-1] - vv[0]))[0]
        out[f"TSL01_{edge}"] = float(tt[outside[-1]] - t0)
    return out


def t_noise(sub, outdir):
    net = head(sub) + OL.format(vcm=VCM, cmac="", difac="ac 1", cfbn="0", cl=CL) + """
.control
noise v(out) Vin dec 20 1 1e9
setplot noise1
wrdata @OUT@/noise.txt inoise_spectrum
let n1k = inoise_spectrum[60]
let n1m = inoise_spectrum[120]
print n1k n1m
setplot noise2
print inoise_total onoise_total
.endc
.end
"""
    v = run(net, outdir, "noise")
    d = np.loadtxt(f"{outdir}/noise.txt")
    f, n = d[:, 0], d[:, 1]
    def at(fx):
        return float(np.interp(np.log10(fx), np.log10(f), n))
    m = (f >= 1) & (f <= 10e6)
    vint = float(np.sqrt(np.trapezoid(n[m] ** 2, f[m])))
    # 1/f corner: where PSD = sqrt(2) * white floor (white = value at 10 MHz)
    band = (f >= 1e4) & (f <= 1e7)
    white = float(n[band].min())
    fc = float(f[np.where(n <= np.sqrt(2) * white)[0][0]])
    return dict(VN_white=white, VN_1k=at(1e3), VN_1M=at(1e6), VN_int_1Hz_10MHz=vint, F_CORNER=fc)


def t_corner(args):
    sub, outdir, c, t, vdd = args
    vcm = round(vdd - 0.7, 3)   # CM tracks the supply: output upper swing limit is VDD-referred
    r = t_ac(sub, outdir, corner=c, temp=t, vdd=vdd, tag=f"corner_{c}_{t}_{vdd}", save=False, vcm=vcm)
    r.update(corner=c, temp=t, vdd=vdd, vcm=vcm)
    return r


def t_mc(args):
    sub, outdir, seed = args
    net = head(sub, corner="tt_mm", lib=MCLIB, seed=seed) + f"""Vin inp 0 {VCM}
XOP vdd vss inp out out ibias fc_opamp
.control
op
let vos = v(out) - v(inp)
print vos
let idd = -i(Vdd)
print idd
.endc
.end
"""
    v = run(net, outdir, f"mc_{seed}")
    try:
        os.remove(f"{outdir}/mc_{seed}.log")
    except OSError:
        pass
    return v.get("vos"), v.get("idd")


def write_mclib():
    open(MCLIB, "w").write(f""".lib tt_mm
.param mc_mm_switch=1
.param mc_pr_switch=0
.include "{LIBDIR}/corners/tt.spice"
.include "{LIBDIR}/r+c/res_typical__cap_typical.spice"
.include "{LIBDIR}/r+c/res_typical__cap_typical__lin.spice"
.include "{LIBDIR}/corners/tt/specialized_cells.spice"
.endl tt_mm
""")


def main():
    netlist, outdir = sys.argv[1], sys.argv[2]
    quick = len(sys.argv) > 3 and sys.argv[3] == "quick"
    os.makedirs(outdir, exist_ok=True)
    sub = load_sub(netlist)
    write_mclib()
    M = {"netlist": netlist}
    with ProcessPoolExecutor(16) as ex:
        futs = {
            "ac": ex.submit(t_ac, sub, outdir),
            "rej": ex.submit(t_rej, sub, outdir),
            "swing": ex.submit(t_swing, sub, outdir),
            "icmr": ex.submit(t_icmr, sub, outdir),
            "tran": ex.submit(t_tran, sub, outdir),
            "noise": ex.submit(t_noise, sub, outdir),
        }
        for k, f in futs.items():
            try:
                M[k] = f.result()
            except Exception as e:
                M[k] = {"error": repr(e)}
            print(k, M[k], flush=True)
        if not quick:
            jobs = [(sub, outdir, c, t, v) for c in ("tt", "ss", "ff", "sf", "fs")
                    for t in (-40, 27, 125) for v in (1.62, 1.8, 1.98)]
            M["corners"] = list(ex.map(t_corner, jobs))
            A = [r["A0"] for r in M["corners"] if r["A0"]]
            G = [r["GBW"] for r in M["corners"] if r["GBW"]]
            P = [r["PM"] for r in M["corners"] if r["PM"]]
            print(f"corners: A0 {min(A):.2f}..{max(A):.2f} dB, GBW {min(G)/1e6:.1f}..{max(G)/1e6:.1f} MHz, "
                  f"PM {min(P):.1f}..{max(P):.1f} deg ({len(A)}/{len(jobs)} ok)", flush=True)
            mc = list(ex.map(t_mc, [(sub, outdir, s) for s in range(1, 201)]))
            vos = np.array([x[0] for x in mc if x[0] is not None])
            M["mc"] = dict(N=len(vos), VOS_MEAN=float(vos.mean()), VOS_STD=float(vos.std(ddof=1)),
                           VOS=vos.tolist())
            print(f"MC offset: N={len(vos)} mean={vos.mean()*1e3:.3f} mV sigma={vos.std(ddof=1)*1e3:.3f} mV", flush=True)
    json.dump(M, open(f"{outdir}/metrics.json", "w"), indent=1)


if __name__ == "__main__":
    main()
