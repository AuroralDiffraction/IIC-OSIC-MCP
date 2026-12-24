"""Fixtures and cases for test_native_tools.py: (tool, [regexes], is_error, images or None, arguments)."""

W = "/tmp/iic_mcp_test"

# runs in the container: cells cut out of the PDK libraries, plus copies with one deliberate fault each
FIXTURES = r'''
import math, os, re, subprocess
import numpy as np
import klayout.db as db
P = "/foss/pdks"
IHP, SKY = P + "/ihp-sg13g2/libs.ref/sg13g2_stdcell", P + "/sky130A/libs.ref/sky130_fd_sc_hd"

def cut(lib, cell, out, edit=None):
    src, dst = db.Layout(), db.Layout()
    src.read(lib)
    dst.dbu = src.dbu
    c = dst.create_cell(cell)
    c.copy_tree(src.cell(cell))
    if edit:
        edit(dst, c)
    dst.write(out)

def subckt(lib, cell, out, old=None, new=None):
    t = re.search(rf"^\.subckt {cell} .*?^\.ends[^\n]*", open(lib).read(), re.M | re.S | re.I).group(0)
    if old:
        assert re.search(old, t), (cell, old)
        t = re.sub(old, new, t, count=1)
    open(out, "w").write(t + "\n")

def sliver(layer):  # a 0.05 um wide line: a width violation, and one more shape for gds_diff
    def edit(ly, c):
        c.shapes(ly.layer(*layer)).insert(db.DBox(-1.0, 1.0, -0.95, 2.0))
    return edit

cut(IHP + "/gds/sg13g2_stdcell.gds", "sg13g2_nand2_1", "nand.gds")
cut(IHP + "/gds/sg13g2_stdcell.gds", "sg13g2_nand2_1", "nand_sliver.gds", sliver((8, 0)))
subckt(IHP + "/spice/sg13g2_stdcell.spice", "sg13g2_nand2_1", "nand.spice")
subckt(IHP + "/spice/sg13g2_stdcell.spice", "sg13g2_nand2_1", "nand_badw.spice", r"(?i)w=\S+", "w=0.5u")
cut(SKY + "/gds/sky130_fd_sc_hd.gds", "sky130_fd_sc_hd__nand2_1", "snand.gds")
subckt(SKY + "/spice/sky130_fd_sc_hd.spice", "sky130_fd_sc_hd__nand2_1", "snand.spice")
subckt(SKY + "/spice/sky130_fd_sc_hd.spice", "sky130_fd_sc_hd__nand2_1", "snand_bad.spice", r"a_113_47# A Y", "a_113_47# B Y")

LIB = ".lib cornerMOSlv.lib mos_tt\n"
OTA = """* 5T OTA, open loop
{lib}vdd vdd 0 1.2
vip inp 0 dc 0.6 ac 0.5
vin inn 0 dc 0.6 ac -0.5
ib vdd nb {ib}
xm5 nb nb 0 0 sg13_lv_nmos w=4u l=1u ng=1
xm0 tail nb 0 0 sg13_lv_nmos w=8u l=1u ng=2
xm1 nm inp tail 0 sg13_lv_nmos w=10u l=0.5u ng=2
xm2 out inn tail 0 sg13_lv_nmos w=10u l=0.5u ng=2
xm3 nm nm vdd vdd sg13_lv_pmos w=10u l=0.5u ng=2
xm4 out nm vdd vdd sg13_lv_pmos w=10u l=0.5u ng=2
{extra}cl out 0 1p
.op
.end
"""
open("pex.spice", "w").write("* pex\nC0 outp 0 1.00f\nC1 outn 0 1.02f\nC2 outp clk 0.30f\nC3 clk 0 1f\n")
open("ota.spice", "w").write(OTA.format(lib=LIB, ib="20u", extra=""))
open("ota_triode.spice", "w").write(OTA.format(lib=LIB, ib="20u", extra="rshort out 0 1k\n"))
open("ota_nolib.spice", "w").write(OTA.format(lib="", ib="20u", extra=""))

# measurements with known answers: gain 1000, pole at 159.155 kHz; RC step with tau = 1 us; 1 kohm noise
open("known.cir", "w").write("""* analytic circuits
vin in 0 dc 0 ac 1 pulse(0 1 1u 1p 1p 100u 200u)
e1 a 0 in 0 1000
r1 a b 1k
c1 b 0 1n
r2 in s 1k
c2 s 0 1n
r3 n 0 1k
.control
set filetype=binary
ac dec 50 10 10g
write known_ac.raw
tran 5n 15u
write known_tran.raw
noise v(n) vin dec 10 1 1meg
setplot noise1
write known_noise.raw
quit
.endc
.end
""")
subprocess.run(["ngspice", "-b", "known.cir"], capture_output=True, check=False)
t = np.arange(20000) / 2e9
w = 2 * math.pi * 1e7 * t
np.savetxt("sine.csv", np.c_[t, np.sin(w) + 0.01 * np.sin(3 * w), np.cos(w), 0.5 + 0 * t],
           delimiter=",", header="time,x,y,flat", comments="")

open("rc_xyce.cir", "w").write("""* RC charge
v1 in 0 pwl(0 0 1n 1)
r1 in out 1k
c1 out 0 1p
.tran 10p 10n
.measure tran t50 when v(out)=0.5
.print tran v(out)
.end
""")
open("bad_xyce.cir", "w").write("* unknown model\nv1 d 0 1\nm1 d d 0 0 nosuch w=1u l=1u\n.op\n.print dc v(d)\n.end\n")
VA = """`include "disciplines.vams"
module myres(a, b);
  inout a, b; electrical a, b;
  parameter real r = 1k from (0:inf);
  analog I(a, b) <+ V(a, b) / {expr};
endmodule
"""
open("res.va", "w").write(VA.format(expr="r"))
open("res_bad.va", "w").write(VA.format(expr="rr"))

# ERC: an inverter, and the same with a floating gate
INV = ".subckt inv A Y VDD VSS\nxp Y {g} VDD VDD sg13_lv_pmos w=2u l=0.13u\nxn Y A VSS VSS sg13_lv_nmos w=1u l=0.13u\n.ends\n"
open("inv.spice", "w").write(INV.format(g="A"))
open("inv_float.spice", "w").write(INV.format(g="nogate"))

open("cnt.v", "w").write("""module cnt(input clk, input rst, input [7:0] d, output reg [7:0] q);
  always @(posedge clk) if (rst) q <= 0; else q <= q + d;
endmodule
""")
open("cnt_bad.v", "w").write(open("cnt.v").read().replace("endmodule", "  missing u0 (.a(clk));\nendmodule"))

# Touchstone: 1 nH in series with 1 ohm (passive, reciprocal), and the same data with a gain of 1.5
f = np.linspace(0.1e9, 10e9, 100)
for name, k in (("ind.s2p", 1.0), ("ind_hot.s2p", 1.5)):
    z = 1 + 2j * math.pi * f * 1e-9
    s11, s21 = z / (z + 100), 100 / (z + 100)
    with open(name, "w") as h:
        h.write("# HZ S RI R 50\n")
        for i in range(len(f)):
            v = [k * x for x in (s11[i], s21[i], s21[i], s11[i])]
            h.write(f"{f[i]:.6e} " + " ".join(f"{x.real:.9f} {x.imag:.9f}" for x in v) + "\n")

open("hello.c", "w").write('#include <stdio.h>\nint main(void) { int s = 0; for (int i = 1; i <= 10; i++) s += i;\n'
                           '  printf("sum %d\\n", s); return s != 55; }\n')
open("crash.c", "w").write("int main(void) { volatile int *p = (int *)0x10; return *p; }\n")
print("fixtures ok")

# ---- verification
open("fifo.sv", "w").write("""module fcnt #(parameter MAX = 9) (input clk, input rst, input en, output reg [3:0] q);
  always @(posedge clk) if (rst) q <= 0; else if (en) q <= (q == MAX) ? 0 : q + 1;
`ifdef FORMAL
  initial assume (rst);
  always @(posedge clk) a_range: assert (rst || $initstate || q <= 9);
  always @(posedge clk) c_top: cover (q == 9);
`endif
endmodule
""")
CDC = """module cdc(input ca, input cb, input d, output reg q);
  reg a, s1{decl};
  always @(posedge ca) a <= d;
  always @(posedge cb) begin {body} end
endmodule
"""
open("cdc_ok.v", "w").write(CDC.format(decl=", s2", body="s1 <= a; s2 <= s1; q <= s2 & d;"))
open("cdc_bad.v", "w").write(CDC.format(decl="", body="s1 <= a & d; q <= s1 ^ a;"))
open("bad.sv", "w").write("module bad(input logic [3:0] a, output logic [1:0] y);\n  assign y = a + nosuch;\nendmodule\n")
open("pkg.sv", "w").write("""package p; typedef enum logic [1:0] {IDLE, RUN} st_t; endpackage
module sm import p::*; #(parameter int W = 4) (input logic clk, rst, go, output logic [W-1:0] n);
  st_t st;
  always_ff @(posedge clk) if (rst) begin st <= IDLE; n <= '0; end
    else unique case (st) IDLE: if (go) st <= RUN; RUN: n <= n + 1'b1; default: st <= IDLE; endcase
endmodule
""")
open("test_fcnt.py", "w").write("""import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge
async def start(d):
    cocotb.start_soon(Clock(d.clk, 10, unit="ns").start())
    d.rst.value, d.en.value = 1, 1
    await FallingEdge(d.clk); await FallingEdge(d.clk)
    d.rst.value = 0
@cocotb.test()
async def wraps(d):
    await start(d)
    for i in range(25):
        await FallingEdge(d.clk)
        assert int(d.q.value) == (i + 1) % 10
""")
open("test_wrong.py", "w").write(open("test_fcnt.py").read().replace("% 10", "% 11"))
VH = """library ieee; use ieee.std_logic_1164.all; use ieee.numeric_std.all;
entity tb is end;
architecture a of tb is signal q : unsigned(3 downto 0) := x"0"; begin
  process begin
    for i in 1 to 5 loop q <= q + 1; wait for 10 ns; end loop;
    assert q = {v} report "q is " & integer'image(to_integer(q)) severity error;
    wait;
  end process;
end;
"""
open("tb_ok.vhd", "w").write(VH.format(v=5))
open("tb_bad.vhd", "w").write(VH.format(v=6))
open("tb_cov.v", "w").write("""`timescale 1ns/1ps
module tb_cov; reg clk = 0, rst = 1, en = 0; wire [3:0] q; fcnt u(clk, rst, en, q); always #5 clk = ~clk;
  initial begin #22 rst = 0; if ($test$plusargs("full")) begin en = 1; #300; end #20 $display("PASS"); $finish; end
endmodule
""")
'''


def setup(m):
    m.call("run_command", command=f"rm -rf {W} && mkdir -p {W}", workdir="/tmp")
    m.call("write_file", path=f"{W}/fixtures.py", content=FIXTURES)
    text, err, _ = m.call("run_command", command="python3 fixtures.py", workdir=W, pdk="ihp-sg13g2")
    if "fixtures ok" not in text:
        raise SystemExit("fixtures failed: " + text)
    # gate-level netlist for sta_run
    text, err, _ = m.call("yosys_synth", files=["cnt.v"], top="cnt", output="cnt_gl.v", pdk="ihp-sg13g2")
    if err:
        raise SystemExit("fixture synthesis failed: " + text)
    # the same netlist with one wrong gate, for equiv_check
    m.call("run_command", workdir=W, command="python3 -c \"import re; t = open('cnt_gl.v').read(); "
           "n = re.sub(r'sg13g2_(nand2|nor2)_1', lambda g: 'sg13g2_' + {'nand2': 'nor2', 'nor2': 'nand2'}[g.group(1)] "
           "+ '_1', t, count=1); assert n != t; open('cnt_mut.v', 'w').write(n)\"")


IHP = {"pdk": "ihp-sg13g2"}
SKY = {"pdk": "sky130A"}
CASES = [
    # catalog and PDK facts
    ("tool_guide", [r"programs in IIC-OSIC-TOOLS", r"\[analog\]"], False, 0, {}),
    ("tool_guide", [r"ngspice \["], False, 0, {"query": "ngspice"}),
    ("tool_guide", [r"Nothing in the catalog"], True, 0, {"query": "zzqqxx"}),
    ("pdk_info", [r"sky130\.lib\.spice tt", r"nfet_01v8"], False, 0, SKY),
    ("pdk_info", [r"8/0 +Metal1\b"], False, 0, {"what": "layers", "find": "metal1", **IHP}),
    ("pdk_info", [r"sg13_lv_nmos"], False, 0, {"what": "devices", "find": "lv_nmos", **IHP}),
    ("pdk_info", [r"no "], True, 0, {"what": "cells", "find": "nosuchcell", **IHP}),
    # analog
    ("op_report", [r"^[67] of 7|6 of 6 MOSFETs saturated", r"xm1\b.*sat"], False, 0, {"netlist": "ota.spice", **IHP}),
    ("op_report", [r"triode", r"xm2|xm4"], False, 0, {"netlist": "ota_triode.spice", **IHP}),
    # ngspice alone evaluates .meas only for the last analysis of a deck
    ("ngspice_run", [r"f3 = 159\d\d\d", r"vend = 0?\.63|vend = 6\.3\d*e-01"], False, 0, {"netlist_text":
        "* rc\nv1 in 0 dc 0 ac 1 pulse(0 1 0 1p 1p 1 2)\nr1 in out 1k\nc1 out 0 1n\n.ac dec 50 1k 100meg\n"
        ".meas ac f3 when vdb(out)=-3.0103\n.tran 10n 3u\n.meas tran vend find v(out) at=1u\n.end\n"}),
    ("ngspice_run", [r"plots: op1, ac1"], False, 0, {"raw": f"{W}/opac.raw", "netlist_text":
        "* div\nv1 a 0 2 ac 1\nr1 a b 1k\nr2 b 0 3k\n.op\n.ac dec 5 1 1k\n.end\n"}),
    ("op_report", [r"no operating point|unknown"], True, 0, {"netlist": "ota_nolib.spice", **IHP}),
    ("gmid_lookup", [r"sg13_lv_nmos w=", r"\b15\b"], False, 0, {"gm_id": [15], "id": 2e-5, "l_um": [0.5], **IHP}),
    ("gmid_lookup", [r"not reachable"], True, 0, {"gm_id": [60], "l_um": [0.5], **IHP}),
    ("measure_waveform", [r"DC gain: 60\.00 dB", r"f-3dB: 159\.\d*kHz", r"unity-gain frequency: 159\.\d*MHz",
                          r"phase margin: 90\.\d deg"], False, 0,
     {"file": "known_ac.raw", "kind": "ac", "signal": "v(b)"}),
    ("measure_waveform", [r"rise time 10-90 %: 2\.19\d*us", r"overshoot: 0\.00"], False, 0,
     {"file": "known_tran.raw", "kind": "step", "signal": "v(s)", "input": "v(in)"}),
    ("measure_waveform", [r"4\.0\d*nV/rtHz"], False, 0, {"file": "known_noise.raw", "kind": "noise"}),
    ("measure_waveform", [r"THD: -40\.0"], False, 0, {"file": "sine.csv", "kind": "spectrum", "signal": "x"}),
    ("measure_waveform", [r"frequency: 10(\.0+)?MHz"], False, 0, {"file": "sine.csv", "kind": "osc", "signal": "y"}),
    ("measure_waveform", [r"no oscillation"], True, 0, {"file": "sine.csv", "kind": "osc", "signal": "flat"}),
    ("xyce_run", [r"Xyce completed", r"t50 = 1\.23\d*e-09"], False, 0, {"netlist": "rc_xyce.cir", "pdk": "sky130A"}),
    ("xyce_run", [r"Xyce FAILED", r"line 3 Model is required"], True, 0, {"netlist": "bad_xyce.cir", "pdk": "sky130A"}),
    ("veriloga_compile", [r"module myres", r"load test: OK"], False, 0, {"file": "res.va"}),
    ("veriloga_compile", [r"FAILED", r"res_bad\.va:5"], True, 0, {"file": "res_bad.va"}),
    # layout
    ("klayout_lvs", [r"LVS: MATCH", r"4 device.s. written as X calls"], False, 0, {"layout": "nand.gds", "schematic": "nand.spice", "run_dir": f"{W}/lvs1", **IHP}),
    ("klayout_lvs", [r"MISMATCH", r"W=0?\.5|0\.5"], True, 0, {"layout": "nand.gds", "schematic": "nand_badw.spice", "run_dir": f"{W}/lvs2", **IHP}),
    ("klayout_lvs", [r"LVS: MATCH"], False, 0, {"layout": "snand.gds", "schematic": "snand.spice", "run_dir": f"{W}/lvs3", **SKY}),
    ("klayout_lvs", [r"MISMATCH"], True, 0, {"layout": "snand.gds", "schematic": "snand_bad.spice", "run_dir": f"{W}/lvs4", **SKY}),
    ("gds_diff", [r"identical"], False, 0, {"layout_a": "nand.gds", "layout_b": "nand.gds", **IHP}),
    ("gds_diff", [r"Metal1"], False, 0, {"layout_a": "nand.gds", "layout_b": "nand_sliver.gds", **IHP}),
    ("gdscheck_drc", [r"M1"], False, 0, {"layout": "nand_sliver.gds", "run_dir": f"{W}/gck", **IHP}),
    ("kpex_extract", [r"fF"], False, 0, {"layout": "snand.gds", "schematic": "snand.spice", "run_dir": f"{W}/kpex", **SKY}),
    ("parasitic_report", [r"ASYMMETRIC", r"coupling to clk"], False, 0, {"netlist": "pex.spice", "pairs": [["outp", "outn"]]}),
    ("parasitic_report", [r"no capacitance on net\(s\) outq"], True, 0, {"netlist": "pex.spice", "pairs": [["outp", "outq"]]}),
    ("parasitic_report", [r"nothing to compare"], True, 0, {"netlist": "snand.spice", "pairs": [["A", "B"]]}),
    ("erc_check", [r"no |0 "], False, 0, {"netlist": "inv.spice", "power": {"VDD": 1.2, "VSS": 0}, "inputs": ["A"],
                                          "run_dir": f"{W}/erc1", **IHP}),
    ("erc_check", [r"float", r"nogate"], True, 0, {"netlist": "inv_float.spice", "power": {"VDD": 1.2, "VSS": 0},
                                                   "inputs": ["A"], "run_dir": f"{W}/erc2", **IHP}),
    ("macro_export", [r"LEF|\.lef"], None, 0, {"layout": "nand.gds", "schematic": "nand.spice", "output": f"{W}/macro", **IHP}),
    ("gds_fill", [r"ihp|gf180"], True, 0, {"layout": "snand.gds", **SKY}),
    # implementation and RF
    ("sta_run", [r"TIMING MET|no violation"], False, 0, {"netlist": ["cnt_gl.v"], "clock_port": "clk", "clock_period_ns": 20, **IHP}),
    ("sta_run", [r"TIMING VIOLATED"], False, 0, {"netlist": ["cnt_gl.v"], "clock_port": "clk", "clock_period_ns": 0.2,
                                                 "output_dir": f"{W}/sta_fast", **IHP}),
    ("sta_run", [r"INVALID", r"clock_port=clk"], True, 0, {"netlist": ["cnt_gl.v"], "output_dir": f"{W}/sta_none", **IHP}),
    ("fpga_build", [r"TIMING MET", r"SB_|ICESTORM_LC"], False, 0, {"files": ["cnt.v"], "top": "cnt"}),
    ("fpga_build", [r"FAILED", r"missing"], True, 0, {"files": ["cnt_bad.v"], "top": "cnt", "output_dir": f"{W}/fpga_bad"}),
    ("sparam_report", [r"VERDICT: PASSIVE, reciprocal", r"1(\.000)? nH"], False, 1, {"file": "ind.s2p"}),
    ("sparam_report", [r"NOT PASSIVE"], False, 1, {"file": "ind_hot.s2p"}),
    ("fit_lumped", [r"REPRODUCES THE DATA"], False, 1, {"file": "ind.s2p"}),
    ("fit_lumped", [r"NOT PASSIVE"], False, 1, {"file": "ind_hot.s2p"}),
    ("inductance_extract", [r"RESULT: L = ", r"Rosa.*: -?0?\.?\d"], False, 1,
     {"shape": "wire", "length_um": 1000, "width_um": 10, "thickness_um": 2, "fmax_ghz": 5}),
    ("inductance_extract", [r"do not fit"], True, 0,
     {"shape": "spiral", "turns": 8, "width_um": 10, "spacing_um": 5, "outer_um": 100, "thickness_um": 2}),
    ("capacitance_extract", [r"both floating.*: 4[78]\.\d* fF"], False, 0,
     {"conductors": {"a": [[0, 0, 0, 50, 100, 1]], "b": [[0, 0, 2, 50, 100, 3]]}, "accuracy": 0.05}),  # Palmer: 48.0 fF
    ("capacitance_extract", [r"touch or overlap"], True, 0,
     {"conductors": {"a": [[0, 0, 0, 1, 1, 1]], "b": [[0, 0, 1, 1, 1, 2]]}, "output_dir": f"{W}/fc_bad"}),
    ("riscv_run", [r"PASS", r"sum 55"], False, 0, {"files": ["hello.c"]}),
    ("riscv_run", [r"CRASHED", r"crash\.c"], True, 0, {"files": ["crash.c"]}),
    # verification
    ("formal_verify", [r"PROVEN", r"a_range"], False, 0, {"files": ["fifo.sv"], "top": "fcnt", "mode": "prove", "run_dir": f"{W}/fv1"}),
    ("formal_verify", [r"FAIL", r"a_range", r"fifo\.sv:5"], True, 0, {"files": ["fifo.sv"], "top": "fcnt", "parameters": {"MAX": 12},
                                                                     "run_dir": f"{W}/fv2"}),
    ("formal_verify", [r"NOTHING WAS PROVEN"], True, 0, {"files": ["cnt.v"], "top": "cnt", "run_dir": f"{W}/fv3"}),
    ("equiv_check", [r"^equivalence: EQUIVALENT"], False, 0, {"gold": ["cnt.v"], "gate": ["cnt_gl.v"], "top": "cnt",
                                                              "run_dir": f"{W}/eq1", **IHP}),
    ("equiv_check", [r"NOT EQUIVALENT"], True, 0, {"gold": ["cnt.v"], "gate": ["cnt_mut.v"], "top": "cnt",
                                                   "run_dir": f"{W}/eq2", **IHP}),
    ("cdc_check", [r"synchronized", r"ok .*a \(ca\)"], False, 0, {"files": ["cdc_ok.v"], "top": "cdc", "run_dir": f"{W}/cdc1"}),
    ("cdc_check", [r"FAIL", r"UNSYNCHRONIZED|LOGIC BEFORE SYNC"], True, 0, {"files": ["cdc_bad.v"], "top": "cdc", "run_dir": f"{W}/cdc2"}),
    ("sv_lint", [r"no errors"], False, 0, {"files": ["pkg.sv"], "top": "sm"}),
    ("sv_lint", [r"FAIL", r"nosuch"], True, 0, {"files": ["bad.sv"], "top": "bad"}),
    ("cocotb_run", [r"PASS, 1 passed", r"wraps"], False, 0, {"files": ["fifo.sv"], "top": "fcnt", "test_module": ["test_fcnt.py"],
                                                             "run_dir": f"{W}/ct1"}),
    ("cocotb_run", [r"FAIL, 0 passed, 1 failed", r"test_wrong\.py:\d+"], True, 0,
     {"files": ["fifo.sv"], "top": "fcnt", "test_module": ["test_wrong.py"], "run_dir": f"{W}/ct2"}),
    ("vhdl_sim", [r": PASS"], False, 0, {"files": ["tb_ok.vhd"], "top": "tb", "run_dir": f"{W}/vh1"}),
    ("vhdl_sim", [r": FAIL", r"q is 5"], True, 0, {"files": ["tb_bad.vhd"], "top": "tb", "simulator": "nvc", "run_dir": f"{W}/vh2"}),
    ("hdl_convert", [r"OK", r"module sm"], False, 0, {"files": ["pkg.sv"], "top": "sm", "output": f"{W}/sm_conv.v"}),
    ("hdl_convert", [r"fail|FAIL"], True, 0, {"files": ["bad.sv"], "top": "nosuchtop", "output": f"{W}/bad_conv.v"}),
    ("coverage_report", [r"testbench passed", r"never executed|never toggled"], False, 0,
     {"files": ["fifo.sv", "tb_cov.v"], "top": "tb_cov", "run_dir": f"{W}/cov1"}),
    ("coverage_report", [r"line 100%"], False, 0,
     {"files": ["fifo.sv", "tb_cov.v"], "top": "tb_cov", "plusargs": ["full"], "run_dir": f"{W}/cov2"}),
]
