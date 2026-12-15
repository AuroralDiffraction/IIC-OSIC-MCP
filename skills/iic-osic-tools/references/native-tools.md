# Native EDA tools (MCP server 3.0)

Each native tool drives one program in batch mode inside the container and returns a parsed digest
(and a picture where one helps), so you don't write wrapper scripts or grep logs. They run through
`eda_helper.py`, which the server copies into the container on first use
(`/tmp/iic_mcp/eda_helper_<hash>.py`). Every tool takes `workdir` (relative paths resolve there,
default `/foss/designs`), `pdk`, `std_cell_library`, and most take `timeout_s` and
`background=true` (run as a job: poll `job_status`; the log ends with the full text and a summary).

If a tool is missing from the tool list, the user runs an older server: use `run_command` with the
commands in `analog-flow.md` / `digital-flow.md`, and suggest re-running the installer.

## Analog

| tool | does | key arguments | returns |
|---|---|---|---|
| `xschem_netlist` | `xschem -q -x -n` with the xschemrc found next to the schematic (or the PDK's) | `schematic`, `format` (spice/verilog/vhdl/spectre/tedax), `lvs`, `top_subckt`, `output` | netlist path, subckts, element counts, messages, netlist text |
| `xschem_export` | schematic → PNG/SVG/PDF on a private Xvfb (light colours) | `schematic`, `format`, `width`, `height`, `dark` | the image |
| `ngspice_run` | runs a netlist; one without `.control` is wrapped so every plot (op, dc, ac, tran, noise…) lands in one binary raw file and `.meas` still print | `netlist` or `netlist_text`, `raw`, `tail_lines` | errors, warning count, every `.meas` value, `.meas` that printed nothing, files written, log tail |
| `plot_waveforms` | raw (ngspice/Xyce), VCD, CSV or wrdata → PNG | `file`, `signals` (names, `db()`, `ph()`, `mag()`, `real()`, `imag()`, `deriv()`, `a-b`), `plot` (`ac`, `tran`, index), `subplots`, `xscale`, `xlim`, `ylim`, `list_only` | the plot + min/max/first/last per signal |
| `magic_drc` | magic `drc(full)` on a `.mag` or GDS | `layout`, `cell`, `style`, `max_boxes` | total, count per rule, example boxes in µm |
| `magic_extract` | magic extraction: `lvs` (devices), `pex` (+C), `rcx` (flattened, +R+C via extresist) | `layout`, `cell`, `mode`, `output`, `cthresh`, `rthresh` | netlist path, subckts and ports, device summary |
| `netgen_lvs` | netgen LVS with the PDK setup | `layout_netlist`, `layout_cell`, `schematic_netlist`, `schematic_cell` | MATCH/MISMATCH, device/net counts, mismatch context, report (+ JSON) |
| `parasitic_report` | per-net C and R from a pex/rcx netlist; symmetry of matched pairs | `netlist`, `pairs` ([["outp","outn"],…]), `tolerance_pct` | top nets, top couplings, pair mismatch with the neighbours that cause it |
| `klayout_drc` | the PDK's KLayout deck: sky130A `sky130A_mr.drc`, gf180mcu `gf180mcu.drc`, IHP `run_drc.py`; or `deck=` | `layout`, `cell`, `options`, `minimum` (IHP), `run_dir` | violations per rule with descriptions and locations, lyrdb path |
| `layout_render` | layout → PNG with the PDK's layer colours (KLayout); `.mag` converted by magic | `layout`, `cell`, `layers`, `hide_layers`, `region` [x1,y1,x2,y2] µm, `width`, `dark` | the image |
| `layout_info` | cells, size, child instances, shapes per layer (PDK names), top-level labels with positions | `layout`, `cell`, `hier_labels` | text |

### Analog chain (schematic to post-layout)
```
xschem_netlist(schematic="amp/xschem/amp.sch", pdk="sky130A")                 # simulation netlist
ngspice_run(netlist="amp/sim/tb_ac.spice", pdk="sky130A")                       # .meas digest + raw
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
  digest lists `.meas` with no result. Then measure inside your own `.control` block, or read the
  value off the raw file (`plot_waveforms` prints min/max/first/last; a short Python script on the
  raw file for anything more).
- `magic_drc` on a GDS reads it first (`gds read`); for big GDS prefer `klayout_drc`.
- `klayout_drc` on a block reports chip-level density rules (IHP `M1.j` … `TM2.c`): pass
  `options={"no_density": true}` and record them as deferred to top level.
- `layout_render` region zooms are the fastest way to review symmetry, dummies and guard rings.

## Digital

| tool | does | key arguments | returns |
|---|---|---|---|
| `verilog_lint` | `verilator --lint-only -Wall --timing` | `files` (globs), `top`, `include_dirs`, `defines`, `waive` | errors, warnings by type, messages |
| `verilog_sim` | `iverilog -g2012` + `vvp`; `gate_level=true` adds the PDK cell models (sky130: `primitives.v` + `<lib>.v`, `FUNCTIONAL UNIT_DELAY=#1`) | `files`, `top`, `defines`, `plusargs`, `workdir` | verdict from PASS/FAIL lines, failure lines, VCD/FST files, output tail |
| `yosys_synth` | Yosys `synth` + `dfflibmap`/`abc` to the PDK's typical liberty (found and unzipped automatically) | `files`, `top`, `liberty`, `clock_period_ns`, `generic` | chip area, cell statistics, warnings, netlist path |
| `librelane_run` | starts `librelane --manual-pdk --pdk $PDK --pdk-root $PDK_ROOT <config>` as a job | `workdir` (folder with the config), `config`, `tag`, `overwrite`, `from_step`, `to_step`, `flow` | job name; poll `job_status` |
| `librelane_report` | reads `final/metrics.json` and `flow.log` of the newest run (or `run_dir`) | `design_dir`, `run_dir`, `all_metrics`, `render` | size, per-corner setup/hold slack, slew/cap/fanout, antenna, IR drop, power, DRC/LVS/XOR, errors, verdict, the layout render |

### Digital chain
```
verilog_lint(files=["uart/rtl/*.v"], top="uart_top", pdk="sky130A")
verilog_sim(files=["uart/rtl/*.v","uart/tb/tb_uart.v"], workdir="uart/sim")
yosys_synth(files=["uart/rtl/*.v"], top="uart_top", clock_period_ns=20, pdk="sky130A")
verilog_sim(files=["uart/rtl/uart_top_synth.v","uart/tb/tb_uart.v"], gate_level=true, workdir="uart/sim")
librelane_run(workdir="uart/librelane", tag="run1", pdk="sky130A")   # then job_status(name=…)
librelane_report(design_dir="uart/librelane")
plot_waveforms(file="uart/sim/tb_uart.vcd", signals=["tb_uart.txd","tb_uart.rxd"])
```

## Everything else

`run_command` and `start_job` remain for tools without a native wrapper: Xyce, qucs-s, VACASK,
OpenROAD/OpenSTA scripts, cocotb, GHDL/NVC, gdsfactory, KLayout LVS (IHP `run_lvs.py`), Monte
Carlo or corner sweeps driven by your own scripts.
