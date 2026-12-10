# LibreLane in IIC-OSIC-TOOLS

Facts below were checked on LibreLane 3.1.0.dev6 (container release of late 2026). Variable names
changed between OpenLane 1, OpenLane 2 and LibreLane: when unsure, grep the installed package
(`/usr/local/lib/python3.12/dist-packages/librelane/`) instead of trusting memory, for example
`grep -rhoE '"[A-Z_]*SLEW[A-Z_]*"' $D/steps/*.py | sort -u`. Deprecated names are accepted with a
warning (for example `DONT_USE_CELLS` → `EXTRA_EXCLUDED_CELLS`).

## Invocation
```bash
cd $PROJ/librelane
librelane --manual-pdk --pdk-root /foss/pdks --pdk sky130A --scl sky130_fd_sc_hd \
          --run-tag run3 --overwrite -j 8 config.json
```
- `--manual-pdk` stops LibreLane from asking Ciel to download the PDK. `PDK_ROOT` is already `/foss/pdks`.
- The container's default PDK is ihp-sg13g2. Without `--pdk sky130A` the run uses IHP.
- `--from <step id>` / `--to <step id>` / `--only <id>` resume or stop (ids are class names such as
  `OpenROAD.GlobalRouting`, `Magic.DRC`). `--last-run` reuses the newest run dir.
- `--flow openinklayout` / `openinopenroad` opens the last run's layout in a GUI (use `launch_gui`).
- `-j 8` is plenty for small blocks; the container has 28 cores.

## Config (`config.json`) keys that mattered
| key | value used | why |
|---|---|---|
| `DESIGN_NAME`, `VERILOG_FILES` (`"dir::../rtl/*.v"` globs work), `CLOCK_PORT`, `CLOCK_PERIOD` | | basics; `dir::` is relative to the config file |
| `FP_SIZING: relative`, `FP_CORE_UTIL` 40, `FP_ASPECT_RATIO` 1 | | die from cell area; final utilization ends near 50 % after buffering |
| `PL_TARGET_DENSITY_PCT` 55 | | placement density; must exceed utilization |
| `IO_DELAY_CONSTRAINT` 20 | % of period | generic SDC: input and output delay on all ports |
| `MAX_FANOUT_CONSTRAINT` 10 | | written into the generic SDC; reported per corner |
| `RUN_LINTER`, `LINTER_INCLUDE_PDK_MODELS: false` | | Verilator lint as step 1 (fast fail on RTL errors) |
| `SYNTH_STRATEGY` `"AREA 0"` | | default ABC area script; `DELAY n` for speed |
| `PNR_CORNERS` | `nom_tt_025C_1v80`, `max_ss_100C_1v60`, `min_ff_n40C_1v95` | corners for placement/CTS/GRT repair estimates |
| `RUN_POST_GRT_DESIGN_REPAIR`, `RUN_POST_GRT_RESIZER_TIMING` | true | repair again with global-route parasitics |
| `EXTRA_EXCLUDED_CELLS` | delay cells, `buf_1`, `clkbuf_1`, `*_0` | removes weak/delay cells from synthesis and PnR (see timing-closure.md) |
| `DESIGN_REPAIR_MAX_SLEW_PCT` / `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` | 35 / 40 | slew margin for repair_design (pre/post GRT) |
| `RUN_HEURISTIC_DIODE_INSERTION` | false | the heuristic adds a diode per long-net sink after repair |
| `DIODE_ON_PORTS` | in | diodes on input ports only |
| `GRT_ANTENNA_REPAIR_ITERS` | 5 | GRT antenna repair (inserts diodes only where needed) |
| `CTS_SINK_CLUSTERING_SIZE` | 10 | keeps clock-leaf fanout within `MAX_FANOUT_CONSTRAINT` |
| `MAGIC_DRC_USE_GDS` | true | DRC on the streamed GDS, not the DEF view |
| `QUIT_ON_TIMING_VIOLATIONS`, `QUIT_ON_MAGIC_DRC`, `QUIT_ON_LVS_ERROR` | false | always produce `final/` to diagnose |

Without `PNR_SDC_FILE`/`SIGNOFF_SDC_FILE` LibreLane uses a generic SDC: one clock on `CLOCK_PORT`,
0.15 ns clock transition, `CLOCK_UNCERTAINTY` 0.25 ns, input and output delays of `IO_DELAY_CONSTRAINT` %
on all ports (the reset included), max transition `MAX_TRANSITION_CONSTRAINT` (0.75 ns for sky130_fd_sc_hd)
and max fanout. Write a custom SDC when ports have real budgets, when there are false paths (async reset,
synchronized inputs) or several clocks.

## Corners (sky130A, from the PDK config)
`STA_CORNERS` = {min,nom,max}_{tt_025C_1v80, ss_100C_1v60, ff_n40C_1v95}: min/nom/max is the RC
extraction corner, the rest is process/temperature/voltage. `DEFAULT_CORNER = nom_tt_025C_1v80`.
Setup is usually worst at `max_ss_100C_1v60` and hold at `min_ff_n40C_1v95`. Sign-off STA (step
`OpenROAD.STAPostPNR`) uses OpenRCX SPEF for all nine.

## Classic flow steps (78 with the config above)
Lint (Verilator, 3 checkers) → `Yosys.JsonHeader`, `Yosys.Synthesis` (+ unmapped/assign checkers) →
`OpenROAD.CheckSDCFiles`, `STAPrePNR` → `Floorplan` → `CutRows`, `TapEndcapInsertion` → `GeneratePDN` →
`GlobalPlacementSkipIO`, `IOPlacement`, `GlobalPlacement` → `RepairDesignPostGPL` → `DetailedPlacement` →
`CTS` → `ResizerTimingPostCTS` (setup and hold repair) → `GlobalRouting` → `CheckAntennas` →
`RepairDesignPostGRT` → `DiodesOnPorts`, (`HeuristicDiodeInsertion`) → `RepairAntennas` →
`ResizerTimingPostGRT` → `DetailedRouting` → `CheckAntennas` → `TrDRC`, disconnected pins, wirelength
checks → `FillInsertion` → `RCX` → `STAPostPNR` → `IRDropReport` → `Magic.StreamOut`, `KLayout.StreamOut`,
`KLayout.Render`, `Magic.WriteLEF` → `KLayout.XOR` → `Magic.DRC`, `KLayout.DRC` → `Magic.SpiceExtraction` →
`Netgen.LVS` → checkers (setup, hold, max slew, max cap) → `Misc.ReportManufacturability`.
The flow of a ~2 k-cell block takes about 3 minutes; Magic DRC/stream-in of the PDK GDS is the
longest single part.

## Run directory
`runs/<tag>/NN-<step>/` per step (logs, reports, `state_out.json`), `resolved.json` (every variable after
defaults; check here what was really used), `flow.log`, `warning.log`, `error.log`, and `final/` with:
`gds/ klayout_gds/ mag/ lef/ def/ odb/ nl/ (netlist) pnl/ (powered netlist) spice/ spef/<corner>/ sdf/<corner>/
lib/<corner>/ sdc/ vh/ json_h/ render/<design>.png metrics.json metrics.csv`.

Where to look:
| question | file |
|---|---|
| all sign-off numbers | `final/metrics.json` (`metrics.py`) |
| per-corner WNS/TNS/violations | `NN-openroad-stapostpnr/summary.rpt` |
| worst paths | `NN-openroad-stapostpnr/<corner>/max.rpt` (setup), `min.rpt` (hold) |
| slew/cap/fanout violators | `NN-openroad-stapostpnr/<corner>/checks.rpt` |
| power by group | `NN-openroad-stapostpnr/<corner>/power.rpt` |
| synthesis cells/area | `NN-yosys-synthesis/reports/stat.json` |
| what the resizer did | `NN-openroad-repairdesign*/…log` (`RSZ-0034..0039`), `NN-openroad-resizertiming*/…log` (`Inserted N hold buffers`) |
| LVS | `NN-netgen-lvs/netgen-lvs.log` ("Circuits match uniquely.") |
| DRC | `NN-magic-drc/reports/`, `NN-klayout-drc/` |

Useful metric keys: `design__die__bbox`, `design__instance__count__stdcell`,
`design__instance__utilization__stdcell`, `design__instance__count__class:sequential_cell`,
`timing__setup__ws`, `timing__hold__ws`, `timing__setup__ws__corner:<c>`, `design__max_slew_violation__count`,
`design__max_fanout_violation__count`, `design__max_cap_violation__count`, `magic__drc_error__count`,
`klayout__drc_error__count`, `design__lvs_error__count`, `design__xor_difference__count`,
`antenna__violating__nets`, `power__total`, `design_powergrid__drop__worst__net:VPWR`, `route__wirelength`.

## Warnings that are harmless
- `[STA-1171] … sky130_ef_io__… default_fanout_load is 0.0`: IO-cell libs that LibreLane loads; ignored.
- `[ORD-2056] … liberty cells do not have LEF masters … dont-use`: same IO libs.
- `'PNR_SDC_FILE' is not defined. Using generic fallback SDC`: expected without a custom SDC.
