# Native EDA tools (MCP server 3.2)

Each native tool drives one program in batch mode inside the container and returns a parsed digest
(and a picture where one helps), so you don't write wrapper scripts or grep logs. They run through
`eda_helper.py` and its `eda_*.py` modules, which the server copies into the container on first use
(`/tmp/iic_mcp/eda_<hash>/`). Every tool takes `workdir` (relative paths resolve there,
default `/foss/designs`), `pdk`, `std_cell_library`, and most take `timeout_s` and
`background=true` (run as a job: poll `job_status`; the log ends with the full text and a summary).

If a tool is missing from the tool list, the user runs an older server: use `run_command` with the
commands in `analog-flow.md` / `digital-flow.md`, and suggest re-running the installer.

Contents: [Find your way](#find-your-way) · [Reading a verdict](#reading-a-verdict) · [Analog](#analog) ·
[Many simulations](#many-simulations) · [Layout](#layout) · [Digital](#digital) · [RF and electromagnetics](#rf-and-electromagnetics) ·
[Everything else](#everything-else)

## Find your way

| tool | does | key arguments |
|---|---|---|
| `tool_guide` | searches a catalog of the installed programs: purpose, when to use it, a command line that was run in the container, pitfalls, and the native tool if there is one | `query` (program name or task words), `area`; no arguments: the list by area |
| `pdk_info` | facts read from the installed PDK | `what`: `overview` (model include lines, a ready MOS instance, corners, decks), `devices` (terminal order, parameters), `cells` (pins, area), `layers` (names, GDS numbers), `sections`; `find` filters by part of the name |

Look device names, corner names and layer numbers up with `pdk_info`: they differ between PDKs and PDK
versions, so names recalled from memory are often wrong for the installed one.

## Reading a verdict

- The tools separate "passed" from "nothing was checked". `NOTHING WAS PROVEN` (formal),
  `NOTHING WAS CHECKED` (VHDL testbench without assertions), `INVALID` (timing analysis without
  constraints), `UNPROVEN` (equivalence) and `not converged` (field solver) are **not** passes. Fix
  the setup and run again; never report them as success.
- An error result means the check failed or could not run: LVS mismatch, failed assertion, ERC error,
  crashed program. Findings you have to judge yourself (DRC boxes, layout differences, a timing
  violation) come back as normal results: read the first line, not only the error flag.
- Two tools of different origin agreeing is worth more than one tool run twice: `klayout_lvs` next to
  `netgen_lvs`, `xyce_run` next to `ngspice_run`, `kpex_extract` next to `magic_extract`,
  `sv_lint` next to `verilog_lint`.

## Analog

| tool | does | key arguments | returns |
|---|---|---|---|
| `xschem_netlist` | `xschem -q -x -n` with the xschemrc found next to the schematic (or the PDK's) | `schematic`, `format` (spice/verilog/vhdl/spectre/tedax), `lvs`, `top_subckt`, `output` | netlist path, subckts, element counts, messages, netlist text |
| `xschem_export` | schematic → PNG/SVG/PDF on a private Xvfb (light colours) | `schematic`, `format`, `width`, `height`, `dark` | the image |
| `ngspice_run` | runs a netlist; one without `.control` is wrapped so every plot (op, dc, ac, tran, noise…) lands in one binary raw file and `.meas` still print | `netlist` or `netlist_text`, `raw`, `tail_lines` | errors, warning count, every `.meas` value, `.meas` that printed nothing, files written, log tail |
| `xyce_run` | runs a Xyce netlist (dot-line analyses, no `.control`), loads the PSP103 plugins for IHP | `netlist` or `netlist_text`, `plugins` (at most 2), `raw`, `hspice` | errors, `.measure` results, output files, solver statistics |
| `op_report` | operating point of every transistor in a testbench, hierarchy flattened | `netlist`, `margin_mv` (default 50), `set` (`{"vin": 0.9}`), `nodes`, `devices` | region, id, vgs, vds, vth, vdsat, gm, gds, gm/id, margin per device; devices in triode, off or below margin; floating nodes; power |
| `gmid_lookup` | gm/Id tables and sizing from the PDK models (sky130A, gf180mcuD, ihp-sg13\*); characterizations are cached | `device` (nmos/pmos/name), `l_um`, `gm_id`, `gm` or `id`, `vds`, `corner` | id/W, vgs, vdsat, gm/gds, fT; with `gm` or `id`: simulated W, fingers and instance lines |
| `veriloga_compile` | OpenVAF: `.va` → `.osdi`, then loads it in ngspice | `file`, `output`, `include_dirs` | ports, parameters, compiler errors with line |
| `plot_waveforms` | raw (ngspice/Xyce), VCD, CSV or wrdata → PNG | `file`, `signals` (names, `db()`, `ph()`, `mag()`, `real()`, `imag()`, `deriv()`, `a-b`), `plot` (`ac`, `tran`, index), `subplots`, `xscale`, `xlim`, `ylim`, `list_only` | the plot + min/max/first/last per signal |
| `measure_waveform` | numbers from a raw, CSV, wrdata or `.prn` file | `file`, `signal` (expression), `kind`: `ac`, `step`, `osc`, `spectrum`, `noise`, `delay`, `stats` | gain, f-3dB, GBW, phase/gain margin; slew, overshoot, settling; frequency, jitter; SNDR, ENOB, SFDR, THD; integrated and spot noise; delays |

### Analog chain (schematic to post-layout)
```
gmid_lookup(device="nmos", gm_id=[15], id=20e-6, l_um=[0.5,1], pdk="sky130A")    # starting sizes
xschem_netlist(schematic="amp/xschem/amp.sch", pdk="sky130A")                 # simulation netlist
op_report(netlist="amp/sim/tb_ac.spice", pdk="sky130A")                         # all saturated? enough margin?
ngspice_run(netlist="amp/sim/tb_ac.spice", pdk="sky130A")                       # .meas digest + raw
measure_waveform(file="amp/sim/tb_ac.raw", kind="ac", signal="v(out)")          # gain, GBW, phase margin
plot_waveforms(file="amp/sim/tb_ac.raw", plot="ac", signals=["db(out)","ph(out)"], subplots=true)
xschem_netlist(schematic="amp/xschem/amp.sch", lvs=true, pdk="sky130A")        # LVS netlist
magic_drc(layout="amp/layout/amp.mag", pdk="sky130A")
klayout_drc(layout="amp/layout/amp.gds", pdk="sky130A")                        # sign-off deck
magic_extract(layout="amp/layout/amp.mag", mode="lvs", pdk="sky130A")
netgen_lvs(layout_netlist="amp/layout/amp_ext.spice", layout_cell="amp",
           schematic_netlist="amp/xschem/netlist/amp_lvs.spice", pdk="sky130A")
magic_extract(layout="amp/layout/amp.mag", mode="rcx", pdk="sky130A")
parasitic_report(netlist="amp/layout/amp_rcx.spice", pairs=[["outp","outn"],["inp","inn"]])
ngspice_run(netlist="amp/sim/tb_ac_post.spice", pdk="sky130A")                 # same testbench, extracted netlist
layout_render(layout="amp/layout/amp.gds", pdk="sky130A")
```
How to judge each result: `analog-layout-guide.md` §9.

Notes
- Batch ngspice in hspice-compatibility mode (`ngbehavior=hsa` from the sky130 `.spiceinit`) does
  not accept every `.meas` form (`vdb()`, `vm()` in `.meas ac` failed silently in testing). The
  digest lists `.meas` with no result. Use `measure_waveform` on the raw file instead.
- Run `op_report` before any AC or transient simulation: it takes about a second and shows a device in
  triode at once, which in a gain plot only looks like "low gain".
- `gmid_lookup` returns *simulated* sizes at the given VDS. fT excludes wiring; for the 3.3 V IHP
  devices it read about 14 % high near 0.55 µm. Confirm the final circuit in ngspice.
- ngspice starts 8 threads per process in this image, so runs you start in parallel yourself slow each other down.
  `sim_submit` gives every run one thread.
- ngspice evaluates `.meas` only for the last analysis of a deck, and the others vanish without a message.
  `ngspice_run` and `sim_submit` evaluate each `.meas` on its own analysis instead.

## Many simulations

A manager in the container runs them in the background, within the CPU and memory limits, for all agents together. How to
use it, choose ranges and methods, and judge a result: skill `iic-osic-sim-daemon`.

| tool | does |
|---|---|
| `sim_submit` | starts one or many runs (parameter sets × corners) and returns at once |
| `sim_wait` | blocks until runs or studies finish and returns their results |
| `sim_status` | slots, queue, own runs and studies (`all_agents=true`: everybody's) |
| `sim_results` | a table of finished runs, all of them in a CSV |
| `sim_stop` | stops own runs or studies, finished results stay |
| `study_start` | searches parameters (and topologies) for values that meet specs in all corners, then improves an objective |
| `study_status` | best point against the specs, edges, sensitivities, history |
| `study_update` | changes ranges, specs, method or budget, adds points, pauses, resumes, stops, adopts |

## Layout

| tool | does | key arguments | returns |
|---|---|---|---|
| `magic_drc` | magic `drc(full)` on a `.mag` or GDS | `layout`, `cell`, `style`, `max_boxes` | total, count per rule, example boxes in µm |
| `magic_extract` | magic extraction: `lvs` (devices), `pex` (+C), `rcx` (flattened, +R+C via extresist) | `layout`, `cell`, `mode`, `output`, `cthresh`, `rthresh` | netlist path, subckts and ports, device summary |
| `netgen_lvs` | netgen LVS with the PDK setup | `layout_netlist`, `layout_cell`, `schematic_netlist`, `schematic_cell` | MATCH/MISMATCH, device/net counts, mismatch context, report (+ JSON) |
| `klayout_lvs` | LVS with the PDK's KLayout deck (all six PDKs); main LVS for IHP, gf180, ics55, asap7 | `layout`, `schematic`, `cell`, `options`, `check_taps` | MATCH/MISMATCH, differing nets, devices and parameters, swapped or missing pin labels |
| `erc_check` | static electrical check of a transistor netlist (CVC), no simulation | `netlist`, `power` `{"VDD": 1.8, "VSS": 0}`, `inputs` | floating gates, supply shorts, wrong bulk ties, overvoltage, missing level shifters |
| `parasitic_report` | per-net C and R from a pex/rcx netlist; symmetry of matched pairs | `netlist`, `pairs` ([["outp","outn"],…]), `tolerance_pct` | top nets, top couplings, pair mismatch with the neighbours that cause it |
| `kpex_extract` | KLayout-PEX: 2.5D engine, magic, or the FasterCap field solver | `layout`, `schematic`, `engine`, `mode` (CC, C, RC, R) | netlist, total C per net, largest couplings |
| `klayout_drc` | the PDK's KLayout deck: sky130A `sky130A_mr.drc`, gf180mcu `gf180mcu.drc`, IHP `run_drc.py`; or `deck=` | `layout`, `cell`, `options`, `minimum` (IHP), `run_dir` | violations per rule with descriptions and locations, lyrdb path |
| `gdscheck_drc` | gdscheck, an independent DRC engine (IHP, gf180) | `layout`, `cell`, `suite`, `decks` | violations per rule with locations |
| `layout_render` | layout → PNG with the PDK's layer colours (KLayout); `.mag` converted by magic | `layout`, `cell`, `layers`, `hide_layers`, `region` [x1,y1,x2,y2] µm, `width`, `dark` | the image |
| `layout_info` | cells, size, child instances, shapes per layer (PDK names), top-level labels with positions | `layout`, `cell`, `hier_labels` | text |
| `gds_diff` | geometric XOR per layer, plus label differences | `layout_a`, `layout_b`, `layers`, `tolerance_um` | IDENTICAL or shapes and area per layer with locations |
| `gds_fill` | density fill for a chip or block (IHP, gf180) | `layout`, `output`, `margin_um` | density per metal before and after, the filled GDS |
| `macro_export` | analog block → LibreLane macro | `layout`, `schematic`, `pins`, `output` | LEF, black-box Verilog, stub liberty, config snippet, pin and strap checks |

### Block to macro
```
klayout_lvs(layout="amp/amp.gds", schematic="amp/amp_lvs.spice", pdk="ihp-sg13g2")   # IHP, gf180: the PDK's own deck
erc_check(netlist="amp/amp_lvs.spice", power={"VDD":1.2,"VSS":0}, inputs=["inp","inn"], pdk="ihp-sg13g2")
gds_diff(layout_a="amp/amp_v1.gds", layout_b="amp/amp_v2.gds", pdk="ihp-sg13g2")      # what did the edit change?
macro_export(layout="amp/amp.gds", schematic="amp/amp_lvs.spice", pdk="ihp-sg13g2")   # LEF, blackbox, lib, config
```
- `klayout_lvs` on IHP: give it an `xschem_netlist(lvs=true)` netlist. Simulation netlists and the PDK's
  standard-cell `.spice` files write devices as `X` calls, and the deck silently drops such circuits.
  The tool rewrites MOS, capacitor, poly resistor and antenna-diode calls to native cards and says how
  many; for other devices (bipolar transistors) it stops and asks for the LVS netlist.
- `klayout_lvs` on sky130: the deck alone reports a match when two pin labels are swapped. The tool
  compares the labels itself and reports it.
- `gdscheck_drc` is fast enough for the edit loop; `klayout_drc` stays the sign-off.
- `kpex_extract` 2.5D and magic can differ widely on well and supply capacitance (14.6 fF against
  216 fF between VDD and VSS on one OTA). Compare signal nets, and use `engine="fastercap"` for small cells.
- `gds_fill` writes a new GDS. Run DRC on the filled file. gf180mcuD filled layouts and
  ihp-sg13cmos5l were not tested.
- `macro_export` checks that the supply straps can be reached; LibreLane stops with PDN-0233 when no
  strap of the chip grid crosses the macro's supply pins.

Notes on DRC and rendering
- `magic_drc` on a GDS reads it first (`gds read`); for big GDS prefer `klayout_drc`.
- `klayout_drc` on a block reports chip-level density rules (IHP `M1.j` … `TM2.c`): pass
  `options={"no_density": true}` and record them as deferred to top level.
- `layout_render` region zooms are the fastest way to review symmetry, dummies and guard rings.

## Digital

| tool | does | key arguments | returns |
|---|---|---|---|
| `verilog_lint` | `verilator --lint-only -Wall --timing` | `files` (globs), `top`, `include_dirs`, `defines`, `waive` | errors, warnings by type, messages |
| `sv_lint` | slang (full SystemVerilog elaboration) and verible rules | `files`, `top`, `waive`, `format` (rewrites the files) | errors and warnings by rule, style remarks |
| `verilog_sim` | `iverilog -g2012` + `vvp`; `gate_level=true` adds the PDK cell models (sky130: `primitives.v` + `<lib>.v`, `FUNCTIONAL UNIT_DELAY=#1`) | `files`, `top`, `defines`, `plusargs`, `workdir` | verdict from PASS/FAIL lines, failure lines, VCD/FST files, output tail |
| `cocotb_run` | cocotb tests without a Makefile on Icarus, Verilator, GHDL or NVC | `files`, `top`, `test_module`, `testcase`, `simulator`, `waves`, `seed` | verdict per test, failing assertion with its line, seed |
| `vhdl_sim` | VHDL testbench on GHDL or NVC, compile order found automatically | `files`, `top`, `std`, `stop_time`, `simulator` | PASS/FAIL from assert messages with time and line, VCD |
| `coverage_report` | Verilator coverage of a Verilog testbench | `files`, `top`, `plusargs` | line, branch, expression, toggle coverage; lines never executed |
| `formal_verify` | SymbiYosys on `assert`/`assume`/`cover` | `files`, `top`, `mode` (bmc, prove, cover), `depth` | PROVEN/FAILED per property, counterexample table and VCD, vacuous assertions |
| `equiv_check` | equivalence of RTL and netlist, or of two RTL versions | `gold`, `gate`, `top`, `reset`, `depth` | EQUIVALENT / NOT EQUIVALENT / UNPROVEN, unmatched registers, counterexample |
| `cdc_check` | clock-domain crossings | `files`, `top`, `clocks` (synchronous groups) | domains, every crossing: synchronized, to review, or unsafe, with file:line |
| `hdl_convert` | SystemVerilog, VHDL or Veryl → Verilog-2005 | `files`, `top`, `output`, `engine` | the converted file, compile check, module ports |
| `yosys_synth` | Yosys `synth` + `dfflibmap`/`abc` to the PDK's typical liberty (found and unzipped automatically) | `files`, `top`, `liberty`, `clock_period_ns`, `generic` | chip area, cell statistics, warnings, netlist path |
| `librelane_run` | starts `librelane --manual-pdk --pdk $PDK --pdk-root $PDK_ROOT <config>` as a job | `workdir` (folder with the config), `config`, `tag`, `overwrite`, `from_step`, `to_step`, `flow` | job name; poll `job_status` |
| `librelane_report` | reads `final/metrics.json` and `flow.log` of the newest run (or `run_dir`) | `design_dir`, `run_dir`, `all_metrics`, `render` | size, per-corner setup/hold slack, slew/cap/fanout, antenna, IR drop, power, DRC/LVS/XOR, errors, verdict, the layout render |
| `sta_run` | OpenSTA at several corners: a netlist with an SDC (or clock port and period), or a finished LibreLane run | `netlist` or `run_dir`, `sdc`, `clock_port`, `clock_period_ns`, `spef`, `corners` | setup/hold slack, fmax, worst paths with their slowest cells, slew/cap/fanout |
| `fpga_build` | Yosys + nextpnr + bitstream for iCE40 or ECP5 | `files`, `top`, `family`, `device`, `constraints`, `freq_mhz` | fit, fmax, critical path with RTL lines, latches |
| `riscv_run` | bare-metal C or assembly on the spike simulator, or a `$readmemh` image | `files`, `mode` (run, hex), `march` | printed output, exit code, crash cause with source line |

### Digital chain
```
verilog_lint(files=["uart/rtl/*.v"], top="uart_top", pdk="sky130A")
cdc_check(files=["uart/rtl/*.v"], top="uart_top")                               # more than one clock?
verilog_sim(files=["uart/rtl/*.v","uart/tb/tb_uart.v"], workdir="uart/sim")
coverage_report(files=["uart/rtl/*.v","uart/tb/tb_uart.v"], top="tb_uart")       # what did the test miss?
formal_verify(files=["uart/rtl/fifo.v"], top="fifo", mode="prove")               # assertions inside `ifdef FORMAL
yosys_synth(files=["uart/rtl/*.v"], top="uart_top", clock_period_ns=20, pdk="sky130A")
equiv_check(gold=["uart/rtl/*.v"], gate=["uart/rtl/uart_top_synth.v"], top="uart_top", pdk="sky130A")
verilog_sim(files=["uart/rtl/uart_top_synth.v","uart/tb/tb_uart.v"], gate_level=true, workdir="uart/sim")
librelane_run(workdir="uart/librelane", tag="run1", pdk="sky130A")   # then job_status(name=…)
librelane_report(design_dir="uart/librelane")
plot_waveforms(file="uart/sim/tb_uart.vcd", signals=["tb_uart.txd","tb_uart.rxd"])
```

Notes
- `equiv_check` replaces most gate-level simulation for logic errors; `verilog_sim(gate_level=true)`
  still checks reset and X behaviour. A netlist with a combinational loop ends in an error that names
  the loop.
- `equiv_check` assumes that registers without an async reset start with equal contents, and lets an `x`
  in the reference match anything. `UNPROVEN` means neither equal nor different: give both designs the
  same register names, or raise `depth`. Tested up to about 400 registers.
- `formal_verify`: a `bmc` pass holds only for `depth` cycles; use `mode="prove"` for all time. Write simple
  clocked assertions: the front ends here reject `|->`, `|=>` and `##`. Liveness is not available.
- `cdc_check` recognises Gray codes and handshakes by structure, and does not judge top-level inputs.
- `coverage_report` needs a testbench that ends with `$finish`.
- `sta_run` reports `INVALID` when no path is constrained: OpenSTA itself exits normally then.

## RF and electromagnetics

| tool | does | key arguments | returns |
|---|---|---|---|
| `sparam_report` | checks and plots a Touchstone file | `file`, `freqs_ghz`, `return_loss_db` | passivity, reciprocity, S values, bandwidth, stability (K, µ, MAG), L, Q and self-resonance of an inductor |
| `fit_lumped` | S-parameters → SPICE subcircuit, simulated again in ngspice | `file`, `structure`, `order`, `max_error` | the subcircuit, error against the data, passivity warning |
| `inductance_extract` | FastHenry: wire or square spiral by dimensions, or an `.inp` file | `shape`, `length_um`, `width_um`, `turns`, `outer_um`, `fmax_ghz` | R, L, Q over frequency, coupling, comparison with textbook formulas |
| `capacitance_extract` | FasterCap: capacitance matrix of boxes or a panel file | `conductors` `{name: [[x1,y1,z1,x2,y2,z2], …]}` in µm, `eps_r`, `accuracy` | pairwise capacitances, convergence, SPICE netlist |

- FastHenry knows no substrate and no capacitance: it gives no self-resonance. For that use openEMS
  or Palace (`tool_guide(query="electromagnetic")` has headless recipes), then `sparam_report` and
  `fit_lumped`.
- `capacitance_extract` uses the collocation scheme. The Galerkin option jumped by tens of percent
  between refinements on thin gaps in testing.
- Do not put a model that `fit_lumped` marks NOT PASSIVE into a transient simulation: it can generate
  energy and diverge.

## Everything else

About a hundred more programs are installed. `tool_guide(query="…")` finds the right one and gives a
command line that was run in this image: openEMS, Palace, gdsfactory, VACASK, CharLib, OpenROAD, FuseSoC,
RgGen, Amaranth, the `sak-*` scripts, and others. Run them with `run_command` or `start_job`.
Entries marked *untested* did not run in testing; the note says why.
