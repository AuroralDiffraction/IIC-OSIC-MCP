#!/usr/bin/env python3
"""Write the xschem schematic, symbol and testbench of the folded-cascode op amp
from the sizing in design.py (FINAL). Devices are connected through net labels."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import design as D

XDIR = f"{D.PROJ}/xschem"
HDR = "v {xschem version=3.4.8RC file_version=1.2}\nG {}\nK {}\nV {}\nS {}\nE {}\n"

# placement (x, y, flip) on the xschem grid; flip=1 mirrors the device (pins on the left)
PLACE = {
    # core, left half / right half mirrored
    "M3": (0, -300, 0),   "M4": (700, -300, 1),
    "M5": (0, -120, 0),   "M6": (700, -120, 1),
    "M7": (0, 120, 0),    "M8": (700, 120, 1),
    "M9": (0, 300, 0),    "M10": (700, 300, 1),
    "M1": (230, 0, 0),    "M2": (470, 0, 1),
    "M0": (350, 200, 1),
    # bias network, left
    "MB1": (-1180, 260, 0), "MB2": (-900, 260, 0), "MB4": (-620, 260, 0),
    "MB3": (-900, -300, 0), "MB3C": (-900, -120, 0), "MB5": (-620, -300, 0),
    "MB6": (-340, -300, 0), "MB6C": (-340, -120, 0), "MB7": (-340, 260, 0),
}

lines, k = [], [0]


def lab(x, y, net, right):
    k[0] += 1
    # lab_pin text sits left of its pin; flip=1 puts it on the right
    lines.append(f"C {{lab_pin.sym}} {x} {y} 0 {1 if right else 0} {{name=l{k[0]} sig_type=std_logic lab={net}}}")


def wire(x1, y1, x2, y2, net):
    lines.append(f"N {x1} {y1} {x2} {y2} {{lab={net}}}")


def device(m, x, y, flip):
    t, d, g, s, b = D.TOPO[m]
    p = D.FINAL[m]
    sym = f"sky130_fd_pr/{t}fet_01v8.sym"
    lines.append(f"C {{{sym}}} {x} {y} 0 {flip} {{name={m} L={p['L']} W={p['W']} nf={p['nf']} mult=1 "
                 f"model={t}fet_01v8 spiceprefix=X}}")
    sx = -1 if flip else 1
    top, bot = (d, s) if t == "n" else (s, d)
    # gate stub (outwards, opposite to the channel side)
    gx = x - 20 * sx
    wire(gx, y, gx - 40 * sx, y, g); lab(gx - 40 * sx, y, g, right=bool(flip))
    # drain/source/bulk stubs on the channel side
    cx = x + 20 * sx
    for yy, net in ((y - 30, top), (y + 30, bot), (y, b)):
        wire(cx, yy, cx + 50 * sx, yy, net); lab(cx + 50 * sx, yy, net, right=not flip)


def schematic():
    for m, (x, y, f) in PLACE.items():
        device(m, x, y, f)
    # ports
    ports = [("ipin", "inp", -1180, -520), ("ipin", "inn", -1180, -480), ("ipin", "ibias", -1180, -440),
             ("opin", "out", -980, -520), ("iopin", "vdd", -980, -480), ("iopin", "vss", -980, -440)]
    for i, (kind, net, x, y) in enumerate(ports):
        lines.append(f"C {{{kind}.sym}} {x} {y} 0 0 {{name=p{i+1} lab={net}}}")
    lines.append("T {Single-stage folded-cascode op amp (sky130A, VDD = 1.8 V, Iref = 10 uA)} -1180 -620 0 0 0.6 0.6 {}")
    lines.append("T {Bias network} -1100 -400 0 0 0.5 0.5 {}")
    lines.append("T {Folded-cascode core} 120 -400 0 0 0.5 0.5 {}")
    open(f"{XDIR}/fc_opamp.sch", "w").write(HDR + "\n".join(lines) + "\n")


def symbol():
    pins = [("vdd", 0, -100, "inout"), ("vss", 0, 100, "inout"), ("inp", -140, -40, "in"),
            ("inn", -140, 40, "in"), ("out", 140, 0, "out"), ("ibias", -60, 100, "in")]
    s = ["v {xschem version=3.4.8RC file_version=1.2}", "G {}",
         'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"\n}', "V {}", "S {}", "E {}",
         "L 4 -100 -80 -100 80 {}", "L 4 -100 -80 100 0 {}", "L 4 -100 80 100 0 {}",
         "L 4 -140 -40 -100 -40 {}", "L 4 -140 40 -100 40 {}", "L 4 100 0 140 0 {}",
         "L 4 0 -100 0 -40 {}", "L 4 0 40 0 100 {}", "L 4 -60 64 -60 100 {}"]
    for n, x, y, d in pins:
        s.append(f"B 5 {x-2.5} {y-2.5} {x+2.5} {y+2.5} {{name={n} dir={d}}}")
    s += ["T {+} -92 -52 0 0 0.3 0.3 {}", "T {-} -92 28 0 0 0.3 0.3 {}",
          "T {inp} -135 -60 0 0 0.2 0.2 {}", "T {inn} -135 20 0 0 0.2 0.2 {}",
          "T {out} 105 -20 0 0 0.2 0.2 {}", "T {vdd} 5 -95 0 0 0.2 0.2 {}",
          "T {vss} 5 80 0 0 0.2 0.2 {}", "T {ibias} -55 80 0 0 0.2 0.2 {}",
          "T {@name} 20 -70 0 0 0.25 0.25 {}", "T {fc_opamp} -50 -10 0 0 0.25 0.25 {}"]
    open(f"{XDIR}/fc_opamp.sym", "w").write("\n".join(s) + "\n")


def testbench():
    L = []
    def lp(x, y, net, right=False):
        k[0] += 1
        L.append(f"C {{lab_pin.sym}} {x} {y} 0 {1 if right else 0} {{name=t{k[0]} sig_type=std_logic lab={net}}}")
    L.append("C {fc_opamp.sym} 0 0 0 0 {name=xop}")
    for n, x, y, right in (("vdd", 0, -100, True), ("vss", 0, 100, True), ("inp", -140, -40, False),
                           ("inn", -140, 40, False), ("out", 140, 0, True), ("ibias", -60, 100, False)):
        lp(x, y, n, right)
    def two(sym, x, y, attrs, ptop, pbot):
        L.append(f"C {{{sym}}} {x} {y} 0 0 {{{attrs}}}"); lp(x, y - 30, ptop, True); lp(x, y + 30, pbot, True)
    two("vsource.sym", -400, -300, "name=Vdd value=1.8", "vdd", "0")
    two("vsource.sym", -300, -300, "name=Vss value=0", "vss", "0")
    two("isource.sym", -200, -300, "name=Iref value=10u", "vdd", "ibias")
    two("vsource.sym", -400, 250, "name=Vcm value=1.1", "cm", "0")
    two("vsource.sym", -300, 250, "name=Vin value=\"dc 0 ac 1\"", "inp", "cm")
    two("ind.sym", 300, -200, "name=Lfb value=1G m=1", "out", "inn")
    two("capa.sym", 300, 200, "name=Cfb value=10 m=1", "inn", "0")
    two("capa.sym", 400, 200, "name=CL value=2p m=1", "out", "0")
    code = ("value=\"\n.lib $::SKYWATER_MODELS/sky130.lib.spice tt\n.param temp=27\n.control\nsave all\nop\n"
            "ac dec 40 1 10G\nlet gdb = vdb(out)\nlet ph = 180/pi*cph(out)\nmeas ac a0 find gdb at=10\n"
            "meas ac gbw when gdb=0 fall=1\nmeas ac phgbw find ph when gdb=0 fall=1\nlet pm = 180 + phgbw\n"
            "print pm\nwrite tb_fc_opamp.raw\n.endc\n\"")
    L.append(f"C {{code_shown.sym}} -450 420 0 0 {{name=SIM only_toplevel=false {code}}}")
    L.append("T {Open-loop AC testbench: DC loop closed through Lfb, AC loop opened by Cfb} -450 -460 0 0 0.45 0.45 {}")
    open(f"{XDIR}/tb_fc_opamp.sch", "w").write(HDR + "\n".join(L) + "\n")


if __name__ == "__main__":
    os.makedirs(XDIR, exist_ok=True)
    schematic(); symbol(); testbench()
    print("wrote", os.listdir(XDIR))
