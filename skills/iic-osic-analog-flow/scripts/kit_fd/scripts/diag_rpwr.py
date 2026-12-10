"""Isolate the effect of extracted supply-net resistance on output CM error, offset and gain (FD OTA)."""
import os, re, sys
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, "/foss/designs/sky130_tele_ota/scripts")
import sims as S

PEX = "/foss/designs/sky130_tele_ota/pex"
SRC = f"{PEX}/tele_ota_rcx_sim.spice"
OUT = "/foss/designs/sky130_tele_ota/sim/diag"
os.makedirs(OUT, exist_ok=True)


def variant(name, short):
    lines = []
    for l in open(SRC):
        if l.startswith("R"):
            f = l.split()
            a, b = f[1], f[2]
            if all(short(n) for n in (a, b)):
                l = f"{f[0]} {a} {b} 0.001\n"
        lines.append(l)
    fn = f"{OUT}/{name}.spice"
    open(fn, "w").write("".join(lines))
    return fn


def job(args):
    name, fn = args
    od = f"{OUT}/{name}"
    os.makedirs(od, exist_ok=True)
    a = S.t_ac(S.load_sub(fn), od, save=False)
    return name, a


jobs = [("rcx_full", SRC),
        ("vdd_R_shorted", variant("vdd_R_shorted", lambda n: re.match(r"^vdd(\.|$)", n))),
        ("vss_R_shorted", variant("vss_R_shorted", lambda n: re.match(r"^vss(\.|$)", n))),
        ("pwr_R_shorted", variant("pwr_R_shorted", lambda n: re.match(r"^(vdd|vss)(\.|$)", n))),
        ("cx", f"{PEX}/tele_ota_cx_sim.spice")]
if __name__ == "__main__":
    with ProcessPoolExecutor(5) as ex:
        for name, r in ex.map(job, jobs):
            print(f"{name:14s} A0={r['A0']:.3f} GBW={r['GBW']/1e6:.2f} PM={r['PM']:.2f} "
                  f"CMerr={r['VOCM_ERR']*1e3:+.3f} mV  Vos={r['VOS_SYS']*1e6:+.2f} uV", flush=True)
