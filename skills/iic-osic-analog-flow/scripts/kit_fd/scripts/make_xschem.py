#!/usr/bin/env python3
"""Write the xschem schematic, symbol and testbench of the fully differential telescopic OTA
from the sizing in design.py (FINAL). Devices are connected through net labels."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import design as D

XDIR = f"{D.PROJ}/xschem"
CELL = D.CELL
HDR = "v {xschem version=3.4.8RC file_version=1.2}\nG {}\nK {}\nV {}\nS {}\nE {}\n"

# placement (x, y, flip) on the xschem grid; flip=1 mirrors the device (pins on the left)
PLACE = {
    # telescopic core: left half / right half mirrored about x = 350
    "M7B": (-160, -480, 0), "M7A": (60, -480, 0), "M8A": (640, -480, 1), "M8B": (860, -480, 1),
    "M5": (60, -260, 0),    "M6": (640, -260, 1),
    "M3": (60, -40, 0),     "M4": (640, -40, 1),
    "M1": (60, 180, 0),     "M2": (640, 180, 1),
    "M0": (350, 380, 1),
    # CMFB (right)
    "MCD1": (1260, -260, 0), "MCD2": (1700, -260, 1),
    "MC1": (1180, 180, 0),  "MC2": (1400, 180, 1), "MC4": (1620, 180, 0), "MC3": (1840, 180, 1),
    "MC0A": (1290, 380, 0), "MC0B": (1730, 380, 0),
    # bias network (left)
    "MB3": (-1100, -480, 0), "MB5": (-820, -480, 0), "MB6": (-540, -480, 0),
    "MB1": (-1100, 380, 0),  "MB2": (-820, 380, 0),  "MB4": (-540, 380, 0), "MB7": (-540, 40, 0), "MB8": (-540, 210, 0),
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
    short = D.model(m).replace("sky130_fd_pr__", "")
    sym = f"sky130_fd_pr/{short}.sym"
    lines.append(f"C {{{sym}}} {x} {y} 0 {flip} {{name={m} L={p['L']} W={p['W']} nf={p['nf']} mult=1 "
                 f"model={short} spiceprefix=X}}")
    sx = -1 if flip else 1
    top, bot = (d, s) if t == "n" else (s, d)
    gx = x - 20 * sx
    wire(gx, y, gx - 40 * sx, y, g); lab(gx - 40 * sx, y, g, right=bool(flip))
    cx = x + 20 * sx
    for yy, net in ((y - 30, top), (y + 30, bot), (y, b)):
        wire(cx, yy, cx + 50 * sx, yy, net); lab(cx + 50 * sx, yy, net, right=not flip)


def schematic():
    for m, (x, y, f) in PLACE.items():
        device(m, x, y, f)
    ports = [("ipin", "inp", -1100, -760), ("ipin", "inn", -1100, -720), ("ipin", "vocm", -1100, -680),
             ("ipin", "ibias", -1100, -640), ("opin", "outp", -880, -760), ("opin", "outn", -880, -720),
             ("iopin", "vdd", -880, -680), ("iopin", "vss", -880, -640)]
    for i, (kind, net, x, y) in enumerate(ports):
        lines.append(f"C {{{kind}.sym}} {x} {y} 0 0 {{name=p{i+1} lab={net}}}")
    lines.append("T {Fully differential telescopic-cascode OTA with CMFB (sky130A, VDD = 1.8 V, Iref = 10 uA)} "
                 "-1100 -880 0 0 0.6 0.6 {}")
    lines.append("T {Bias network} -1060 -600 0 0 0.5 0.5 {}")
    lines.append("T {Telescopic core} 160 -620 0 0 0.5 0.5 {}")
    lines.append("T {CMFB: two LVT sense pairs, MCD2 drives M7B/M8B} 1140 -620 0 0 0.5 0.5 {}")
    open(f"{XDIR}/{CELL}.sch", "w").write(HDR + "\n".join(lines) + "\n")


SYM_PINS = [("vdd", 0, -100, "inout"), ("vss", 0, 100, "inout"), ("inp", -140, -40, "in"),
            ("inn", -140, 40, "in"), ("outp", 140, -40, "out"), ("outn", 140, 40, "out"),
            ("vocm", 60, 100, "in"), ("ibias", -60, 100, "in")]


def symbol():
    s = ["v {xschem version=3.4.8RC file_version=1.2}", "G {}",
         'K {type=subcircuit\nformat="@name @pinlist @symname"\ntemplate="name=x1"\n}', "V {}", "S {}", "E {}",
         "L 4 -100 -80 -100 80 {}", "L 4 -100 -80 100 -20 {}", "L 4 -100 80 100 20 {}", "L 4 100 -20 100 20 {}",
         "L 4 -140 -40 -100 -40 {}", "L 4 -140 40 -100 40 {}", "L 4 100 -12 120 -12 {}", "L 4 120 -12 120 -40 {}",
         "L 4 120 -40 140 -40 {}", "L 4 100 12 120 12 {}", "L 4 120 12 120 40 {}", "L 4 120 40 140 40 {}",
         "L 4 0 -100 0 -50 {}", "L 4 0 50 0 100 {}", "L 4 -60 68 -60 100 {}", "L 4 60 32 60 100 {}"]
    for n, x, y, d in SYM_PINS:
        s.append(f"B 5 {x-2.5} {y-2.5} {x+2.5} {y+2.5} {{name={n} dir={d}}}")
    s += ["T {+} -92 -52 0 0 0.3 0.3 {}", "T {-} -92 28 0 0 0.3 0.3 {}",
          "T {inp} -135 -60 0 0 0.2 0.2 {}", "T {inn} -135 20 0 0 0.2 0.2 {}",
          "T {outp} 105 -60 0 0 0.2 0.2 {}", "T {outn} 105 45 0 0 0.2 0.2 {}",
          "T {vdd} 5 -95 0 0 0.2 0.2 {}", "T {vss} 5 80 0 0 0.2 0.2 {}",
          "T {ibias} -55 80 0 0 0.2 0.2 {}", "T {vocm} 65 80 0 0 0.2 0.2 {}",
          "T {@name} 20 -80 0 0 0.25 0.25 {}", f"T {{{CELL}}} -60 -10 0 0 0.25 0.25 {{}}"]
    open(f"{XDIR}/{CELL}.sym", "w").write("\n".join(s) + "\n")


def testbench():
    L = []
    def lp(x, y, net, right=False):
        k[0] += 1
        L.append(f"C {{lab_pin.sym}} {x} {y} 0 {1 if right else 0} {{name=t{k[0]} sig_type=std_logic lab={net}}}")
    L.append(f"C {{{CELL}.sym}} 0 0 0 0 {{name=xop}}")
    for n, x, y, d in SYM_PINS:
        lp(x, y, n, right=x > 0 or (x == 0))
    def two(sym, x, y, attrs, ptop, pbot):
        L.append(f"C {{{sym}}} {x} {y} 0 0 {{{attrs}}}"); lp(x, y - 30, ptop, True); lp(x, y + 30, pbot, True)
    two("vsource.sym", -500, -300, "name=Vdd value=1.8", "vdd", "0")
    two("vsource.sym", -400, -300, "name=Vss value=0", "vss", "0")
    two("isource.sym", -300, -300, "name=Iref value=10u", "vdd", "ibias")
    two("vsource.sym", -200, -300, f"name=Vocm value={D.vocm_for(D.VDD)}", "vocm", "0")
    two("capa.sym", 350, -200, "name=CLp value=2p m=1", "outp", "0")
    two("capa.sym", 450, -200, "name=CLn value=2p m=1", "outn", "0")
    code = ("value=\"\n.lib $::SKYWATER_MODELS/sky130.lib.spice tt\n.param temp=27\n"
            f"* DC servo: input = vd - LPF(vod), tau = 1e10 s (DC loop closed, AC loop open)\n"
            f"Vcmi cmi 0 {D.VICM}\nEp inp cmi vx 0 0.5\nEn inn cmi vx 0 -0.5\nVd vx vfb dc 0 ac 1\n"
            "Efb fbe 0 outn outp 1\nRfb fbe vfb 1e9\nCfb vfb 0 10\n"
            ".control\nsave all\nop\nac dec 40 1 10G\nlet vo = v(outp)-v(outn)\nlet gdb = db(vo)\n"
            "let ph = 180/pi*cph(vo)\nmeas ac a0 find gdb at=10\nmeas ac gbw when gdb=0 fall=1\n"
            "meas ac phgbw find ph when gdb=0 fall=1\nlet pm = 180 + phgbw\nprint pm\n"
            f"write tb_{CELL}.raw\n.endc\n\"")
    L.append(f"C {{code_shown.sym}} -520 200 0 0 {{name=SIM only_toplevel=false {code}}}")
    L.append("T {Open-loop differential AC: DC servo closes the loop at DC only; CMFB sets the output CM} "
             "-520 -460 0 0 0.45 0.45 {}")
    open(f"{XDIR}/tb_{CELL}.sch", "w").write(HDR + "\n".join(L) + "\n")


if __name__ == "__main__":
    os.makedirs(XDIR, exist_ok=True)
    schematic(); symbol(); testbench()
    print("wrote", sorted(os.listdir(XDIR)))
