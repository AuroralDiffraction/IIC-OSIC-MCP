# Digital flow: RTL to GDS

Checked on IIC-OSIC-TOOLS 2026.11 (LibreLane 3.1): an 8-bit counter in sky130A went from RTL to a
DRC/LVS-clean GDS in about 80 s with the commands below. For a complete worked example (kit scripts,
multi-corner timing closure, gate-level simulation, report) use the **iic-osic-digital-flow** skill.

## Project skeleton
```
/foss/designs/<proj>/
  src/<top>.v (.sv, .vhd)     RTL
  tb/                          testbenches (Icarus/Verilator/cocotb)
  config.json                  LibreLane configuration
  runs/RUN_<date>/             LibreLane output (one per run; final/ holds the results)
```

## 1. RTL simulation and lint
Native tools: `verilog_lint`, `sv_lint`, `cdc_check`, `verilog_sim`, `cocotb_run`, `vhdl_sim`,
`coverage_report`, `formal_verify` (arguments in `native-tools.md`). The commands behind them, for cases
they don't cover:
```bash
iverilog -g2012 -o sim.vvp tb/tb_top.v src/top.v && vvp sim.vvp      # $dumpfile/$dumpvars → .vcd
verilator --lint-only -Wall src/top.v
verilator --binary -j 0 --trace tb/tb_top.sv src/top.v && obj_dir/Vtb_top
make -C tb SIM=icarus TOPLEVEL=top MODULE=test_top                   # cocotb (Makefile with include $(shell cocotb-config --makefiles)/Makefile.sim)
yosys -p "read_verilog -sv src/top.v; synth -top top; stat"           # quick synthesis sanity check
```
Waveforms: GTKWave/Surfer via `launch_gui` + `screenshot`, or plot selected signals from the VCD
with Python and `view_image`.

## 2. LibreLane configuration
Minimal `config.json` (paths relative to the config with `dir::`):
```json
{
  "DESIGN_NAME": "counter",
  "VERILOG_FILES": "dir::src/counter.v",
  "CLOCK_PORT": "clk",
  "CLOCK_PERIOD": 20,
  "FP_CORE_UTIL": 30
}
```
Common additions: `"FP_SIZING": "absolute", "DIE_AREA": [0, 0, 200, 200]`, `"PL_TARGET_DENSITY_PCT"`,
`"FP_PIN_ORDER_CFG": "dir::pin_order.cfg"`, `"PNR_SDC_FILE"` / `"SIGNOFF_SDC_FILE"`,
`"MACROS"` for hard macros (GDS, LEF, netlist/lib, placement), `"VERILOG_DEFINES"`. Only
`DESIGN_DIR`, `PDK`, `PDKPATH` and `STD_CELL_LIBRARY` are available as variables in JSON/YAML configs.
PDK defaults live in `$PDKPATH/libs.tech/librelane/config.tcl` and `…/$STD_CELL_LIBRARY/config.tcl`.

## 3. Run
```bash
librelane --manual-pdk --pdk "$PDK" --pdk-root "$PDK_ROOT" config.json
```
- `--manual-pdk` is required in the container (PDKs are pre-installed, not managed by ciel; without
  it LibreLane tries to download a PDK).
- Run through `start_job` with `pdk=`; small designs take minutes, larger ones much longer.
- Useful options: `--run-tag <name>`, `--last-run`, `--from <step>`/`--to <step>`/`--only <step>`,
  `--flow classic|optimizing|chip|openinklayout|openinopenroad|openinmagic`, `--overwrite`.
- Change the PDK with `--pdk` (and `--scl` for another std-cell library); with `pdk=` on the tool call
  `$PDK`/`$STD_CELL_LIBRARY` already match.

## 4. Results
`runs/<tag>/final/`: `gds/<top>.gds`, `def`, `lef`, `lib`, `nl` (netlist), `pnl` (powered netlist),
`spef`, `sdf`, `spice`, `render/<top>.png` (KLayout render: show it with `view_image`),
`metrics.json`/`metrics.csv` (~350 values). Per-step folders `NN-<tool>-<step>/` hold logs and reports;
`flow.log`, `warning.log`, `error.log` at the run root.
`librelane_report` digests them; `sta_run(run_dir=…)` lists the worst paths with their slowest cells;
`equiv_check(gold=[RTL], gate=[final/nl/<top>.nl.v], top=…)` proves the final netlist against the RTL.

Key metrics to report:
```bash
python3 - <<'EOF'
import json, glob
m = json.load(open(sorted(glob.glob("runs/*/final/metrics.json"))[-1]))
for k in ["design__instance__count", "design__die__area", "timing__setup__ws", "timing__hold__ws",
          "route__drc_errors", "magic__drc_error__count", "klayout__drc_error__count",
          "design__lvs_error__count", "route__antenna_violation__count", "power__total"]:
    print(f"{k:36s} {m.get(k)}")
EOF
```
Negative `timing__setup__ws` (worst slack, ns) means the clock period is not met: relax
`CLOCK_PERIOD`, pipeline, or let the `optimizing` flow resize. Non-zero DRC/LVS/antenna counts: open
the step's report (`NN-magic-drc`, `NN-netgen-lvs`, `NN-openroad-checkantennas`).

## 5. Per-PDK notes
- sky130A: `sky130_fd_sc_hd` default; also `hdll`, `hs`, `ms`, `ls`, `lp`, `hvl` if installed.
- gf180mcuD: `gf180mcu_fd_sc_mcu7t5v0` (default) or `mcu9t5v0`; 5 V cells; set the metal stack options
  per the PDK config.
- ihp-sg13g2 / sg13cmos5l: `sg13g2_stdcell`; KLayout DRC is the sign-off reference. Chip-level
  (pad ring, seal ring, fill) flows: the JKU templates (`iic-jku/ihp-sg13g2-ams-chip-template`).
- ics55: digital only; KLayout streamout; education/research tapeouts only.
- asap7: predictive; good for algorithmic PPA experiments, not for tapeout.

## 6. Mixed-signal integration
Harden the analog block first: GDS, LEF (`magic` `lef write`, or from KLayout), a Verilog blackbox
(`(* blackbox *) module amp(...)` with power pins under `USE_POWER_PINS`), and a liberty stub if it has
timing arcs. Add it under `MACROS` with a fixed placement and connect its power pins to the PDN
(`PDN_MACRO_CONNECTIONS`). Run top-level DRC/LVS through LibreLane, then simulate the top level with the
extracted analog netlist where it matters.
