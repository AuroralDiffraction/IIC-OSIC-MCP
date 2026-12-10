import copy
from concurrent.futures import ProcessPoolExecutor
import design as D

CORNERS = (("tt", 27), ("ss", 125), ("ff", -40), ("sf", 27), ("fs", 27))


def one(args):
    L, c, t = args
    sz = copy.deepcopy(D.FINAL); sz["MB5"]["L"] = L
    rr, _ = D.tb_op(sz, corner=c, temp=t)
    ac = D.tb_ac(sz, corner=c, temp=t)
    mg = lambda m: abs(rr[m]["vds"]) - abs(rr[m]["vdsat"])
    return (L, c, t, ac["A0"], ac["GBW"], ac["PM"], rr["v(vbpc)"], -rr["i(vdd)"],
            mg("M3"), rr["M3"]["gm"] / rr["M3"]["gds"], mg("MB4"), mg("M10"), mg("M0"), mg("M6"), mg("MB6C"))


jobs = [(L, c, t) for L in (1.0, 1.25, 1.5, 1.75) for c, t in CORNERS]
with ProcessPoolExecutor(14) as ex:
    for r in ex.map(one, jobs):
        print(f"MB5 L={r[0]:4.2f} {r[1]}/{r[2]:4d}: A0={r[3]:6.2f} GBW={r[4]/1e6:5.1f} PM={r[5]:5.1f} vbpc={r[6]:.3f} "
              f"Idd={r[7]*1e6:6.1f}uA | margins M3={r[8]:.3f}(gm/gds {r[9]:.0f}) MB4={r[10]:.3f} M10={r[11]:.3f} "
              f"M0={r[12]:.3f} M6={r[13]:.3f} MB6C={r[14]:.3f}")
