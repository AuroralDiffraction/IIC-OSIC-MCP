#!/usr/bin/env python3
"""
Characterization suite for the fully differential telescopic OTA. Runs on any netlist that defines
  .subckt tele_ota vdd vss inp inn outp outn vocm ibias      (schematic or extracted)

usage: python3 sims.py <netlist.spice> <outdir> [quick]
writes <outdir>/metrics.json and raw data files (*.txt) for plotting.

Differential open-loop measurements use a DC servo: the amplifier input is vx = vd - LPF(vod) with a
1e10 s time constant, so the DC loop is closed (offset servoed out, vod(DC) = Vos) while every AC
frequency >= 1 Hz sees the open loop. vod = v(outp) - v(outn) = +A (v(inp) - v(inn)).
"""
import json, os, re, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np

LIBDIR = "/foss/pdks/sky130A/libs.tech/ngspice"
LIB = f"{LIBDIR}/sky130.lib.spice"
CELL = "tele_ota"
VDD, CL, IREF, VICM = 1.8, 2e-12, 10e-6, 0.9
CS = CF = 1e-12          # unity-magnitude capacitive feedback loop for transients
HERE = os.path.dirname(os.path.abspath(__file__))
MCLIB = os.path.join(HERE, "tt_mm.lib.spice")
XOP = f"XOP vdd vss inp inn outp outn vocm ibias {CELL}"


def vocm_for(vdd):
    return round(0.5 * vdd + 0.1, 4)


VOCM = vocm_for(VDD)


def load_sub(path):
    s = open(path).read()
    s = re.sub(r"^\*\*\.subckt", ".subckt", s, flags=re.M)
    s = re.sub(r"^\*\*\.ends", ".ends", s, flags=re.M)
    s = re.sub(r"^\.end\s*$", "", s, flags=re.M)
    return s


def run(net, outdir, name, keep_log=True):
    wd = tempfile.mkdtemp(prefix=name + "_", dir="/tmp")
    open(f"{wd}/tb.spice", "w").write(net.replace("@OUT@", outdir))
    r = subprocess.run(["ngspice", "-b", "tb.spice"], cwd=wd, capture_output=True, text=True, timeout=3000)
    log = r.stdout + r.stderr
    if keep_log:
        open(f"{outdir}/{name}.log", "w").write(log)
    vals = {}
    for line in log.splitlines():
        m = re.match(r"^\s*([a-z_0-9]+)\s*=\s*([-+0-9.eE]+)", line)
        if m:
            vals[m.group(1)] = float(m.group(2))
    return vals


def head(sub, corner="tt", temp=27, vdd=VDD, lib=LIB, seed=None, opts=""):
    opt = f".option seed={seed}\n" if seed is not None else ""
    return (f"* tb\n.lib {lib} {corner}\n.temp {temp}\n{opt}{opts}{sub}\n"
            f"Vdd vdd 0 {vdd}\nVss vss 0 0\nIref vdd ibias {IREF}\n")


def servo(vicm=VICM, vocm=VOCM, cl=CL, dac="ac 1", cmac="", ocmac=""):
    return (f"Vcmi cmi 0 {vicm} {cmac}\nEp inp cmi vx 0 0.5\nEn inn cmi vx 0 -0.5\n"
            f"Vd vx vfb dc 0 {dac}\nEfb fbe 0 outn outp 1\nRfb fbe vfb 1e9\nCfb vfb 0 10\n"
            f"Vocm vocm 0 {vocm} {ocmac}\n{XOP}\nCLp outp 0 {cl}\nCLn outn 0 {cl}\n")


# ------------------------------------------------------------------ open-loop differential AC
def t_ac(sub, outdir, corner="tt", temp=27, vdd=VDD, tag="ac", save=True, vicm=VICM, vocm=None):
    vocm = vocm_for(vdd) if vocm is None else vocm
    net = head(sub, corner, temp, vdd) + servo(vicm, vocm) + f"""
.control
op
let idd = -i(Vdd)
print idd
let vocm_err = (v(outp)+v(outn))/2 - v(vocm)
print vocm_err
let vos = v(outp)-v(outn)
print vos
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
meas ac g180 find gdb when ph=-180 fall=1
{"wrdata @OUT@/" + tag + ".txt gdb ph" if save else ""}
.endc
.end
"""
    v = run(net, outdir, tag, keep_log=save)
    gm = -v["g180"] if "g180" in v else None
    return dict(A0=v.get("a0"), GBW=v.get("gbw"), PM=v.get("pm"), f3dB=v.get("f3db"), GM=gm,
                IDD=v.get("idd"), P=v.get("idd", 0) * vdd, VOCM_ERR=v.get("vocm_err"), VOS_SYS=v.get("vos"))


# ------------------------------------------------------------------ CMFB loop, closed-loop view
def t_cm(sub, outdir, corner="tt", temp=27, vdd=VDD, tag="cm", save=True):
    """Vocm -> output CM transfer (closed CMFB loop): DC tracking, -3 dB bandwidth, peaking;
    plus a 50 mV Vocm step: overshoot and 1 % settling. Works on any netlist (no loop break)."""
    vocm = vocm_for(vdd)
    net = head(sub, corner, temp, vdd) + servo(VICM, vocm, dac="", ocmac="ac 1") + f"""
.control
ac dec 40 1 10e9
let vc = (v(outp)+v(outn))/2
let cdb = db(vc)
let cph = 180/pi*cph(vc)
meas ac cm0 find cdb at=10
meas ac cmpk max cdb
meas ac cmbw when cdb=-3 fall=1
{"wrdata @OUT@/" + tag + "_ac.txt cdb cph" if save else ""}
.endc
.end
"""
    v = run(net, outdir, tag + "_ac", keep_log=save)
    out = dict(CM_DC=v.get("cm0"), CM_PEAK=v.get("cmpk"), CM_BW=v.get("cmbw"))
    if not save:
        return out
    net = head(sub, corner, temp, vdd) + servo(VICM, f"pulse({vocm} {vocm + 0.05} 20n 0.5n 0.5n 300n 700n)",
                                                dac="") + """
.control
tran 20p 650n
wrdata @OUT@/cm_step.txt v(outp) v(outn)
.endc
.end
"""
    run(net, outdir, "cm_step")
    d = np.loadtxt(f"{outdir}/cm_step.txt")
    t, vc = d[:, 0], (d[:, 1] + d[:, 3]) / 2
    m = (t >= 20e-9) & (t <= 320e-9)
    tt, vv = t[m], vc[m]
    v0, v1 = vv[0], vv[-1]
    step = v1 - v0
    os_ = max(0.0, (vv.max() - v1) / step * 100)
    outside = np.where(np.abs(vv - v1) > 0.01 * abs(step))[0]
    ts = float(tt[outside[-1]] - 20e-9) if len(outside) else 0.0
    # equivalent second-order phase margin from overshoot
    if os_ > 0.01:
        lo = np.log(os_ / 100)
        z = -lo / np.sqrt(np.pi ** 2 + lo ** 2)
    else:
        z = 1.0
    pm_eq = float(np.degrees(np.arctan(2 * z / np.sqrt(np.sqrt(1 + 4 * z ** 4) - 2 * z ** 2))))
    out.update(CM_STEP_OS=float(os_), CM_STEP_TS1=ts, CM_STEP_GAIN=float(step / 0.05), CM_PM_EQ=pm_eq)
    return out


# ------------------------------------------------------------------ rejection (nominal)
def t_rej(sub, outdir):
    """Differential gain and the CM-input / supply transfers to the differential and CM outputs.
    For a perfectly symmetric (schematic) netlist the transfers to vod vanish: use the MC numbers."""
    net = head(sub) + servo() + """
.control
ac dec 20 1 1e9
let ad = db(mag(v(outp)-v(outn)) + 1e-20)
meas ac ad10 find ad at=10
wrdata @OUT@/rej_ad.txt ad
alter @vd[acmag] = 0
alter @vcmi[acmag] = 1
ac dec 20 1 1e9
let acmdm = db(mag(v(outp)-v(outn)) + 1e-20)
let acmcm = db(mag((v(outp)+v(outn))/2) + 1e-20)
meas ac acmdm10 find acmdm at=10
meas ac acmcm10 find acmcm at=10
wrdata @OUT@/rej_acm.txt acmdm acmcm
alter @vcmi[acmag] = 0
alter @vdd[acmag] = 1
ac dec 20 1 1e9
let adddm = db(mag(v(outp)-v(outn)) + 1e-20)
let addcm = db(mag((v(outp)+v(outn))/2) + 1e-20)
meas ac adddm10 find adddm at=10
meas ac addcm10 find addcm at=10
wrdata @OUT@/rej_add.txt adddm addcm
alter @vdd[acmag] = 0
alter @vss[acmag] = 1
ac dec 20 1 1e9
let assdm = db(mag(v(outp)-v(outn)) + 1e-20)
let asscm = db(mag((v(outp)+v(outn))/2) + 1e-20)
meas ac assdm10 find assdm at=10
meas ac asscm10 find asscm at=10
wrdata @OUT@/rej_ass.txt assdm asscm
.endc
.end
"""
    v = run(net, outdir, "rej")
    ad = v.get("ad10")
    return dict(Ad_dB=ad, Acm_dm_dB=v.get("acmdm10"), Acm_cm_dB=v.get("acmcm10"),
                Add_dm_dB=v.get("adddm10"), Add_cm_dB=v.get("addcm10"),
                Ass_dm_dB=v.get("assdm10"), Ass_cm_dB=v.get("asscm10"),
                CMRR=ad - v["acmdm10"] if "acmdm10" in v else None,
                PSRRp=ad - v["adddm10"] if "adddm10" in v else None,
                PSRRn=ad - v["assdm10"] if "assdm10" in v else None,
                PSRRp_cm=-v["addcm10"] if "addcm10" in v else None,
                PSRRn_cm=-v["asscm10"] if "asscm10" in v else None)


# ------------------------------------------------------------------ output swing
def t_swing(sub, outdir):
    """Output swing: the servo sets vod = vd (vd swept in 25 mV steps); at each operating point the
    open-loop small-signal gain at 10 Hz is measured. Range where the gain stays >= A0/2 (-6 dB)
    and >= 60 dB."""
    vals = np.round(np.arange(-1.0, 1.0001, 0.025), 4)
    lines = []
    for k, vv in enumerate(vals):
        lines += [f"alter vd = {vv}", "op", f"let p{k} = v(outp)", f"print p{k}", f"let n{k} = v(outn)",
                  f"print n{k}", "ac lin 1 10 10", f"let a{k} = mag(v(outp)-v(outn))", f"print a{k}"]
    net = head(sub) + servo() + ".control\n" + "\n".join(lines) + "\n.endc\n.end\n"
    v = run(net, outdir, "swing")
    vop = np.array([v.get(f"p{k}", np.nan) for k in range(len(vals))])
    von = np.array([v.get(f"n{k}", np.nan) for k in range(len(vals))])
    g = np.array([v.get(f"a{k}", np.nan) for k in range(len(vals))])
    vod = vop - von
    np.savetxt(f"{outdir}/swing_gain.txt", np.c_[vod, vop, von, g])
    i0 = int(np.argmin(np.abs(vals)))
    a0 = float(g[i0])
    def rng(th):
        lo = hi = i0
        while lo - 1 >= 0 and g[lo - 1] >= th:
            lo -= 1
        while hi + 1 < len(g) and g[hi + 1] >= th:
            hi += 1
        return float(vod[lo]), float(vod[hi]), float(min(vop[lo], vop[hi])), float(max(vop[lo], vop[hi]))
    l6, h6, pl6, ph6 = rng(0.5 * a0)
    l60, h60, _, _ = rng(1000.0)
    return dict(GAIN_DC=a0, VOD_LO=l6, VOD_HI=h6, VODPP=h6 - l6, OUTP_LO=pl6, OUTP_HI=ph6,
                VOD60_LO=l60, VOD60_HI=h60, VODPP60=h60 - l60)


# ------------------------------------------------------------------ input CM range
def t_icmr(sub, outdir):
    """Sweep the input CM (servo, unrolled alter loop); A0 and output CM error at each point.
    Range: A0 within 3 dB of its value at VICM and the output CM within 25 mV of Vocm."""
    vals = np.round(np.arange(0.5, 1.401, 0.02), 3)
    lines = []
    for k, vv in enumerate(vals):
        lines += [f"alter vcmi = {vv}", "op", f"let e{k} = (v(outp)+v(outn))/2 - v(vocm)", f"print e{k}",
                  "ac lin 1 10 10", f"let a{k} = db(v(outp)-v(outn))", f"print a{k}"]
    net = head(sub) + servo() + ".control\n" + "\n".join(lines) + "\n.endc\n.end\n"
    v = run(net, outdir, "icmr")
    a = np.array([v.get(f"a{k}", np.nan) for k in range(len(vals))])
    e = np.array([v.get(f"e{k}", np.nan) for k in range(len(vals))])
    np.savetxt(f"{outdir}/icmr.txt", np.c_[vals, a, e])
    i0 = int(np.argmin(np.abs(vals - VICM)))
    ok = (a >= a[i0] - 3) & (np.abs(e) < 0.025)
    lo = hi = i0
    while lo - 1 >= 0 and ok[lo - 1]:
        lo -= 1
    while hi + 1 < len(vals) and ok[hi + 1]:
        hi += 1
    return dict(ICMR_LO=float(vals[lo]), ICMR_HI=float(vals[hi]), A0_AT_VICM=float(a[i0]))


# ------------------------------------------------------------------ closed-loop transients
def cl_net(sub, amp, tstop="900n"):
    """Unity-magnitude closed loop: Cs = Cf = 1 pF with 1 GOhm DC paths in parallel (Rs = Rf, so the DC
    and AC dividers match). Each half is inverting (outn = -sp); with the crossed feedback the
    differential gain vod/vid is +1. Source CM chosen so the amplifier input CM sits at VICM."""
    vsc = 2 * VICM - VOCM
    a = amp / 4
    return head(sub) + f"""Vsp sp 0 pulse({vsc - a} {vsc + a} 20n 0.1n 0.1n 400n 1u)
Vsn sn 0 pulse({vsc + a} {vsc - a} 20n 0.1n 0.1n 400n 1u)
Csp sp inp {CS}
Rsp sp inp 1e9
Csn sn inn {CS}
Rsn sn inn 1e9
Cfp outn inp {CF}
Rfp outn inp 1e9
Cfn outp inn {CF}
Rfn outp inn 1e9
Vocm vocm 0 {VOCM}
{XOP}
CLp outp 0 {CL}
CLn outn 0 {CL}
.control
tran 10p {tstop}
wrdata @OUT@/@NAME@.txt v(outp) v(outn)
.endc
.end
"""


def t_tran(sub, outdir):
    out = {}
    for name, amp in (("tran_small", 0.1), ("tran_large", 0.8)):
        run(cl_net(sub, amp).replace("@NAME@", name), outdir, name)
        d = np.loadtxt(f"{outdir}/{name}.txt")
        t, vod = d[:, 0], d[:, 1] - d[:, 3]
        np.savetxt(f"{outdir}/{name}_vod.txt", np.c_[t, vod, (d[:, 1] + d[:, 3]) / 2])
        # "fall" = first edge (sn falls, sp rises, vod rises); "rise" = second edge
        for edge, t0, t1 in (("fall", 20e-9, 420e-9), ("rise", 420.1e-9, 820e-9)):
            m = (t >= t0) & (t <= t1)
            tt, vv = t[m], vod[m]
            vinit, vfin = vv[0], vv[-1]
            step = vfin - vinit
            if name == "tran_small":
                os_ = (np.max(vv) - vfin) / step * 100 if step > 0 else (vfin - np.min(vv)) / -step * 100
                out[f"OS_{edge}"] = float(max(os_, 0))
                for tol, key in ((0.01, "TS1"), (0.001, "TS01")):
                    outside = np.where(np.abs(vv - vfin) > tol * abs(step))[0]
                    out[f"{key}_{edge}"] = float(tt[outside[-1]] - t0) if len(outside) else 0.0
                # vod/vid: +1 for this loop (on the first edge sp rises and vod rises by the same step;
                # the edge names "fall"/"rise" refer to the source sn, kept for key compatibility)
                out["GAIN_CL"] = float(step / amp) if edge == "fall" else out.get("GAIN_CL")
            else:
                lo, hi = vinit + 0.1 * step, vinit + 0.9 * step
                cond_lo = (vv >= lo) if step > 0 else (vv <= lo)
                cond_hi = (vv >= hi) if step > 0 else (vv <= hi)
                a, b = tt[np.argmax(cond_lo)], tt[np.argmax(cond_hi)]
                out[f"SR_{edge}"] = float(abs(hi - lo) / (b - a) / 1e6)      # differential V/us, 10-90 %
                # slew rate from the 15-45 % part of the transition: after the capacitive feedthrough
                # jump of the input edge (~7 % of the step) and before the loop leaves slewing
                # (input error < ~sqrt(2) Vov, i.e. the last ~40 % of this 0.8 V step is linear settling)
                l15, l45 = vinit + 0.15 * step, vinit + 0.45 * step
                c15 = (vv >= l15) if step > 0 else (vv <= l15)
                c45 = (vv >= l45) if step > 0 else (vv <= l45)
                t15, t45 = tt[np.argmax(c15)], tt[np.argmax(c45)]
                out[f"SRM_{edge}"] = float(abs(l45 - l15) / (t45 - t15) / 1e6)
                outside = np.where(np.abs(vv - vfin) > 0.001 * abs(step))[0]
                out[f"TSL01_{edge}"] = float(tt[outside[-1]] - t0) if len(outside) else 0.0
                out[f"OSL_{edge}"] = float(max(0, ((np.max(vv) - vfin) / step if step > 0
                                                   else (vfin - np.min(vv)) / -step) * 100))
        # output CM disturbance during the large step, relative to the pre-step CM (the static CM
        # error is reported separately as VOCM_ERR)
        if name == "tran_large":
            vc = (d[:, 1] + d[:, 3]) / 2
            base = float(np.mean(vc[(t > 15e-9) & (t < 19.5e-9)]))
            out["CM_DISTURB"] = float(np.max(np.abs(vc[(t > 20e-9) & (t < 400e-9)] - base)))
            out["CM_BEFORE"] = base - VOCM
    return out


# ------------------------------------------------------------------ noise
def t_noise(sub, outdir):
    net = head(sub) + servo() + """
.control
noise v(outp,outn) Vd dec 20 1 1e9
setplot noise1
wrdata @OUT@/noise.txt inoise_spectrum
setplot noise2
print inoise_total onoise_total
.endc
.end
"""
    run(net, outdir, "noise")
    d = np.loadtxt(f"{outdir}/noise.txt")
    f, n = d[:, 0], d[:, 1]
    def at(fx):
        return float(np.interp(np.log10(fx), np.log10(f), n))
    m = (f >= 1) & (f <= 10e6)
    vint = float(np.sqrt(np.trapezoid(n[m] ** 2, f[m])))
    band = (f >= 1e4) & (f <= 1e7)
    white = float(n[band].min())
    fc = float(f[np.where(n <= np.sqrt(2) * white)[0][0]])
    return dict(VN_white=white, VN_1k=at(1e3), VN_1M=at(1e6), VN_int_1Hz_10MHz=vint, F_CORNER=fc)


# ------------------------------------------------------------------ PVT and Monte Carlo
def t_corner(args):
    sub, outdir, c, t, vdd = args
    r = t_ac(sub, outdir, corner=c, temp=t, vdd=vdd, tag=f"corner_{c}_{t}_{vdd}", save=False)
    r.update(t_cm(sub, outdir, corner=c, temp=t, vdd=vdd, tag=f"cmc_{c}_{t}_{vdd}", save=False))
    r.update(corner=c, temp=t, vdd=vdd, vocm=vocm_for(vdd), vicm=VICM)
    return r


def t_mc(args):
    sub, outdir, seed = args
    net = head(sub, corner="tt_mm", lib=MCLIB, seed=seed) + servo() + """
.control
op
let vos = v(outp)-v(outn)
print vos
let cme = (v(outp)+v(outn))/2 - v(vocm)
print cme
let idd = -i(Vdd)
print idd
ac lin 1 10 10
let ad = db(mag(v(outp)-v(outn)) + 1e-20)
print ad
alter @vd[acmag] = 0
alter @vcmi[acmag] = 1
ac lin 1 10 10
let acm = db(mag(v(outp)-v(outn)) + 1e-20)
print acm
alter @vcmi[acmag] = 0
alter @vdd[acmag] = 1
ac lin 1 10 10
let add = db(mag(v(outp)-v(outn)) + 1e-20)
print add
alter @vdd[acmag] = 0
alter @vss[acmag] = 1
ac lin 1 10 10
let ass = db(mag(v(outp)-v(outn)) + 1e-20)
print ass
.endc
.end
"""
    v = run(net, outdir, f"mc_{seed}", keep_log=False)
    return {k: v.get(k) for k in ("vos", "cme", "idd", "ad", "acm", "add", "ass")}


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


def stats(x):
    x = np.array([v for v in x if v is not None], dtype=float)
    return dict(N=int(len(x)), MEAN=float(x.mean()), STD=float(x.std(ddof=1)), MIN=float(x.min()),
                MAX=float(x.max()), P1=float(np.percentile(x, 1)), P50=float(np.percentile(x, 50)))


def main():
    netlist, outdir = sys.argv[1], sys.argv[2]
    quick = len(sys.argv) > 3 and sys.argv[3] == "quick"
    nmc = 200
    os.makedirs(outdir, exist_ok=True)
    sub = load_sub(netlist)
    write_mclib()
    M = {"netlist": netlist, "VICM": VICM, "VOCM": VOCM, "CL": CL}
    with ProcessPoolExecutor(16) as ex:
        futs = {
            "ac": ex.submit(t_ac, sub, outdir),
            "cm": ex.submit(t_cm, sub, outdir),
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
        json.dump(M, open(f"{outdir}/metrics.json", "w"), indent=1)
        if not quick:
            jobs = [(sub, outdir, c, t, v) for c in ("tt", "ss", "ff", "sf", "fs")
                    for t in (-40, 27, 125) for v in (1.62, 1.8, 1.98)]
            M["corners"] = list(ex.map(t_corner, jobs))
            A = [r["A0"] for r in M["corners"] if r["A0"]]
            G = [r["GBW"] for r in M["corners"] if r["GBW"]]
            P = [r["PM"] for r in M["corners"] if r["PM"]]
            K = [r["CM_PEAK"] for r in M["corners"] if r["CM_PEAK"] is not None]
            E = [abs(r["VOCM_ERR"]) for r in M["corners"] if r["VOCM_ERR"] is not None]
            print(f"corners: A0 {min(A):.2f}..{max(A):.2f} dB, GBW {min(G)/1e6:.1f}..{max(G)/1e6:.1f} MHz, "
                  f"PM {min(P):.1f}..{max(P):.1f} deg, CM peak max {max(K):.2f} dB, |CM err| max {max(E)*1e3:.1f} mV "
                  f"({len(A)}/{len(jobs)} ok)", flush=True)
            json.dump(M, open(f"{outdir}/metrics.json", "w"), indent=1)
            mc = list(ex.map(t_mc, [(sub, outdir, s) for s in range(1, nmc + 1)]))
            ok = [r for r in mc if r["vos"] is not None and r["ad"] is not None]
            cmrr = [r["ad"] - r["acm"] for r in ok]
            psp = [r["ad"] - r["add"] for r in ok]
            psn = [r["ad"] - r["ass"] for r in ok]
            M["mc"] = dict(N=len(ok), VOS=stats([r["vos"] for r in ok]), CME=stats([r["cme"] for r in ok]),
                           CMRR=stats(cmrr), PSRRp=stats(psp), PSRRn=stats(psn), AD=stats([r["ad"] for r in ok]),
                           raw=ok)
            print(f"MC N={len(ok)}: Vos sigma={M['mc']['VOS']['STD']*1e3:.3f} mV mean={M['mc']['VOS']['MEAN']*1e3:.3f} mV; "
                  f"CMRR median {M['mc']['CMRR']['P50']:.1f} dB (1% {M['mc']['CMRR']['P1']:.1f}); "
                  f"PSRR+ median {M['mc']['PSRRp']['P50']:.1f} dB; PSRR- median {M['mc']['PSRRn']['P50']:.1f} dB; "
                  f"CM err sigma {M['mc']['CME']['STD']*1e3:.2f} mV", flush=True)
    json.dump(M, open(f"{outdir}/metrics.json", "w"), indent=1)


if __name__ == "__main__":
    main()
