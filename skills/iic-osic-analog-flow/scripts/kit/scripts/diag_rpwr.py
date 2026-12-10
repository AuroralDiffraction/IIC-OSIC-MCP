"""Isolate the effect of extracted supply-net resistance on offset / CMRR / PSRR."""
import json, os, re, sys
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, "/foss/designs/sky130_fc_opamp/scripts")
import sims as S

SRC = "/foss/designs/sky130_fc_opamp/pex/fc_opamp_rcx_sim.spice"
OUT = "/foss/designs/sky130_fc_opamp/sim/diag"
os.makedirs(OUT, exist_ok=True)


def variant(name, keep):
    lines = []
    for l in open(SRC):
        if l.startswith("R"):
            f = l.split()
            a, b, v = f[1], f[2], float(f[3])
            pwr = all(re.match(r"^(vdd|vss)(\.|$)", n) for n in (a, b))
            if pwr and not keep(v):
                l = f"{f[0]} {a} {b} 0.001\n"
        lines.append(l)
    fn = f"{OUT}/{name}.spice"
    open(fn, "w").write("".join(lines))
    return fn


def job(args):
    name, fn = args
    sub = S.load_sub(fn)
    od = f"{OUT}/{name}"
    os.makedirs(od, exist_ok=True)
    a = S.t_ac(sub, od); r = S.t_rej(sub, od); s = S.t_swing(sub, od)
    return name, dict(A0=a["A0"], GBW=a["GBW"], PM=a["PM"], VOUT=a["VOUT"], CMRR=r["CMRR"],
                      PSRRp=r["PSRRp"], PSRRn=r["PSRRn"], VOS=s["VOS_SYS"])


jobs = [("rcx_full", SRC),
        ("pwrR_shorted", variant("pwrR_shorted", lambda v: False)),
        ("pwrR_lt1k_only", variant("pwrR_lt1k_only", lambda v: v < 1e3)),
        ("cx", "/foss/designs/sky130_fc_opamp/pex/fc_opamp_cx_sim.spice")]
with ProcessPoolExecutor(4) as ex:
    for name, r in ex.map(job, jobs):
        print(f"{name:16s} " + "  ".join(f"{k}={v:.4g}" for k, v in r.items()), flush=True)
