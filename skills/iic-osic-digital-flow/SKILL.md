---
name: iic-osic-digital-flow
description: "Example digital flow for the iic-osic-tools MCP server, reusable as a template: Verilog RTL to a sign-off-clean GDSII on sky130A with LibreLane (Yosys, OpenROAD, Magic, KLayout, Netgen) in IIC-OSIC-TOOLS, with debugged kit scripts. Covers synthesizable RTL, Verilator lint, self-checking Icarus testbenches, gate-level simulation, LibreLane configuration, multi-corner timing closure (setup, hold, max slew, max fanout, antenna), DRC/LVS/XOR sign-off, layout renders, waveform plots, iteration logs and IEEE-style reports. Includes the UART controller reference workflow. Use it whenever the user asks to design, verify, synthesize, place and route, harden or tape out a digital block (UART, SPI, I2C, FIFO, counter, FSM, ALU, CPU core, accelerator...) in the open-source flow, mentions LibreLane, OpenLane, OpenROAD, Yosys, RTL-to-GDS or sky130 standard cells, or needs to fix a LibreLane timing, slew, DRC or LVS failure Load the iic-osic-tools skill too, for the connection, PDK selection and generic flows."
---

# Example digital flow: RTL to GDS in sky130A via the IIC-OSIC-TOOLS MCP server

This skill is the worked digital example for the generic **iic-osic-tools** MCP server and skill. It
captures a complete, proven RTL-to-GDS flow, used end to end on a UART controller with a configurable
baud rate and FIFOs (`examples/uart/`, walked through in the repository's `docs/examples/uart/`). The
design went from RTL to a GDS that is clean at all nine sign-off corners, plus an IEEE report, in
seven flow runs of about 3 minutes each, all inside the user's container. Reuse the kit scripts rather
than rewriting them: each one was debugged against real tool output, and every pitfall below cost a
flow iteration to find. For another PDK, keep the structure and change `--pdk`/`--scl`, the cell
names in `EXTRA_EXCLUDED_CELLS` and the cell models in `sim_gls.sh` (`iic-osic-tools` →
`references/pdks.md`, `references/digital-flow.md`).

Companion skills: `iic-osic-tools` (connection, PDKs, generic flows) and `iic-osic-analog-flow`.

## 0. Check the connection first

Connection, tools, PDK switching and container facts are in the **iic-osic-tools** skill (load it).
Its tools appear as `…iic-osic-tools__*` (in linked cloud sessions
`mcp__remote-devices__iic-osic-tools__*`; load them with one ToolSearch `select:` call). Start with
`environment`, then confirm this flow's tools:
`run_command "librelane --version | tail -3; which yosys openroad iverilog verilator magic netgen klayout; ls /foss/designs"`.
LibreLane 3.x reports `LibreLane v3.1.0…`. If the tools are missing, see that skill's
`references/container-and-mcp.md` (one-line installer). Never type into noVNC: never enter the VNC
password.

Container facts: Ubuntu 24.04, user uid 1000, designs in `/foss/designs` (persistent; it is the Windows
folder `%USERPROFILE%\eda\designs` on a default install), PDKs in `/foss/pdks`, `PDK_ROOT=/foss/pdks`.
The **default PDK is ihp-sg13g2**: always pass `--pdk sky130A --scl sky130_fd_sc_hd --manual-pdk
--pdk-root /foss/pdks` to LibreLane (`run_flow.sh` does). **If `/foss/designs` is visible from
Claude's side** (check `%USERPROFILE%\eda\designs` with a file tool), write and read files there
directly: it saves the `write_file` round trips and lets you open PNG/PDF results without the
screenshot channel.

**Server 3.0 native tools** cover the routine steps without shell plumbing: `verilog_lint`,
`verilog_sim` (`gate_level=true` adds the cell models), `yosys_synth` (area and cell statistics
against the typical liberty), `librelane_run` (starts the flow as a job) and `librelane_report`
(per-corner slack, slew/cap/fanout, antenna, DRC/LVS/XOR, verdict and the render). Arguments: the
**iic-osic-tools** skill's `references/native-tools.md`. The kit scripts below still work and add
the iteration log, timing diagnosis and report.

## 1. Ground rules (why they matter)

1. **The relay times out after about 140 s.** A LibreLane run takes 3+ minutes even for a small block.
   With MCP server 2.0 use `start_job` (`name=flow_<tag>`, `command="bash $PROJ/scripts/run_flow.sh <tag>"`
   after `source /foss/designs/<proj>/env.sh`) and poll `job_status`; `view_image` shows PNG renders
   and plots directly. With older servers, or as an alternative:
   Launch it detached: `launch_gui "bash $PROJ/scripts/run_job.sh flow_<tag> bash $PROJ/scripts/run_flow.sh <tag>"`.
   Then poll with `for i in $(seq 1 26); do grep -q '^DONE' log && break; sleep 5; done` (≈130 s per
   call). Always write `$PROJ` as an absolute path inside `launch_gui`: it expands variables in its outer
   shell before anything is sourced.
2. **`rc=2` does not mean "no GDS".** LibreLane's checker steps (timing, slew, DRC, LVS) fail the run
   *after* `final/` is written when `QUIT_ON_*` is false. Judge a run by `final/metrics.json`
   (`scripts/metrics.py`), never by the return code alone.
3. **Output is clipped to 30 kB** and every call prints two `[INFO] Final PATH…` lines. Print summaries
   (`metrics.py`, `diag_timing.py`, `collect_runs.py`), not raw reports.
4. **Line endings.** Files written from Windows have CRLF: run `sed -i 's/\r$//' scripts/*.sh scripts/*.py`
   before executing them (`new_project.sh` does it for the kit).
5. **Patch files with a script file, not a bash heredoc**, when the text has backslashes (LaTeX, regexes,
   Verilog escaped names). A heredoc through `python -` turned `\a` into a BEL character and `\t` into a tab.
   Write the patch script with the file tool using raw strings, assert each replacement occurs once, run it.
6. **Keep each run.** Use a new `--run-tag` per iteration (`run1`, `run2`, …) and log what changed:
   the iteration table is the backbone of the report, and comparing runs finds causes (about 375 MB per run;
   tell the user they can delete old runs).
7. **Never `pkill -f` a pattern that also appears in your own command line** (exit 143). Kill by `pgrep -x`.

## 2. Bootstrap a project

The kit (`scripts/kit/`) mirrors a project tree: `env.sh`, `librelane/config.template.json`, `scripts/`.
1. If `/foss/designs/_iic_digital_kit` exists (the repository installer's `--deploy-kits` puts it there),
   use it. Otherwise copy `scripts/kit/` there: with a file copy if the designs folder is shared, else
   with `write_file` (one call per file).
2. `bash /foss/designs/_iic_digital_kit/scripts/new_project.sh /foss/designs/_iic_digital_kit /foss/designs/<proj> <top> [clk] [period_ns]`
3. Put RTL in `rtl/*.v` and the testbench in `tb/tb_<top without _top>.v`, then `source <proj>/env.sh`
   (sets `PROJ DESIGN TB PDK_ROOT PDK STD_CELL_LIBRARY CELL_VERILOG`).

| script | role |
|---|---|
| `new_project.sh` | creates the tree and `librelane/config.json` from the proven template |
| `run_job.sh` | detached job with `logs/<name>.log`, last line `DONE rc=<n>` |
| `sim_rtl.sh` | Verilator `-Wall` lint + Icarus RTL simulation (expects `RESULT: n checks, m errors`) |
| `sim_gls.sh [tag] [nl\|pnl]` | gate-level simulation of the final netlist with sky130 functional models |
| `run_flow.sh <tag> [args]` | LibreLane Classic flow on sky130A, prints metrics at the end |
| `metrics.py <run>` | sign-off summary: area, cells, WNS/TNS per corner, violations, power, DRC/LVS/XOR, IR |
| `diag_timing.py <run> [corner]` | **first stop for any timing/slew problem**: per-corner table, worst setup/hold path mapped to RTL registers with the slowest stages, cell types driving slew violations, fanout violators, hold buffers, diodes |
| `collect_runs.py [out.json]` | iteration table of all runs with the config knobs that differ |
| `render_layout.py` | KLayout batch PNG: whole macro and a 40 µm zoom (`klayout -z -rd gds=… -rd out=… -r`) |
| `plot_vcd.py` | timing diagram of chosen signals from a VCD (no VCD library needed) |
| `report_data.py [tag]` | every number for the report → `report/data/bundle.json` |

## 3. Workflow

Use a task list. The stages and the commands that worked:

**3.1 Specification.** Fix the function, interface (bus, ports), parameters, target clock and PDK corner
set up front, and tell the user. Ask (one `AskUserQuestion`, up to four questions) only for genuinely open
choices: bus protocol, clock target, depth/width parameters, report format. For a UART the defaults were:
16× oversampling, 16-bit divisor, 16-deep FIFOs, parity/stop configurable, 100 MHz.

**3.2 RTL.** Write synthesizable Verilog-2005 that Yosys and Verilator both accept. Rules and reasons:
`references/rtl-guidelines.md`. The essentials: `` `default_nettype none ``, **no `` `timescale `` in RTL**
(LibreLane's lint step flags TIMESCALEMOD against its cell blackboxes, 494 warnings), active-low async
reset on every flop, no latches, no combinational loops, parameters for sizes. Keep long arithmetic out
of single-cycle paths that start and end in the same counter (precompute `DIV-1` into a register).

**3.3 Verify the RTL** (`bash $PROJ/scripts/sim_rtl.sh | tee $PROJ/logs/sim_rtl.log`). The testbench is
self-checking. It counts checks and errors, prints `RESULT: <n> checks, <m> errors` and
`TEST PASSED|FAILED`, has a global timeout, and guards `$dumpvars` with `` `ifndef NO_VCD ``. Model the
external world (serial line, SPI slave, memory) as behavioural tasks that check every transfer against an
expected queue. Cover reset values, full/empty corners, error injection, and configuration changes on the
fly. Add a sweep of a physical tolerance where one exists (baud mismatch for a UART). Patterns and
pitfalls: `references/verification.md`.

**3.4 Configure LibreLane.** Start from `config.template.json`: it already holds the settings the UART
needed to close. Set `CLOCK_PERIOD`, then `FP_CORE_UTIL` (40 %) and `PL_TARGET_DENSITY_PCT` (55 %) for small
blocks. `IO_DELAY_CONSTRAINT` 20 % gives 2 ns at 10 ns. Variable meanings, corners, step list and
run-directory layout: `references/librelane.md`.

**3.5 Run the flow** detached (§1.1). About 3 minutes and 78 steps for ~2 k cells. Then:
```bash
python3 $PROJ/scripts/metrics.py $PROJ/librelane/runs/<tag>           # sign-off summary
python3 $PROJ/scripts/diag_timing.py $PROJ/librelane/runs/<tag>       # if anything is red
python3 $PROJ/scripts/collect_runs.py                                  # iteration table
```

**3.6 Close timing and electrical rules.** Change one thing per run and record why. The order that
worked, with the evidence each step needs, is in `references/timing-closure.md`. In short:
1. Read the worst path (`diag_timing.py`). If one stage is a delay cell (`clkdlybuf4s*`, `dlygate*`,
   `dlymetal*`) used as a buffer, exclude those cells (`EXTRA_EXCLUDED_CELLS`): 1.37 ns of a failing
   path was one `clkdlybuf4s50_1`.
2. `PNR_CORNERS` alone changes nothing for the resizer steps: they already use `STA_CORNERS`.
3. Fanout/slew violations whose nets carry `ANTENNA__*` diode pins come from the heuristic diode step,
   which runs *after* repair. If global routing reports 0 antenna violations, set
   `RUN_HEURISTIC_DIODE_INSERTION: false` (450 → 24 diodes, fanout violations 43 → 0).
4. Residual slews only at `max_ss` are estimate-vs-RCX gaps: repair at `max_ss_100C_1v60`/`min_ff_n40C_1v95`,
   add 35–40 % slew margin, exclude `buf_1`, `clkbuf_1`, `*_0` drivers (54 → 13 → 0 violations).
5. If the remaining critical path is your own logic, **fix the RTL**, not the flow: the baud generator
   rewrite moved the worst slack from +0.028 ns to +1.149 ns.

**3.7 Sign-off checks.** All must hold on the final run:
`magic__drc_error__count = klayout__drc_error__count = 0`, LVS log line "Circuits match uniquely",
`design__xor_difference__count = 0`, `antenna__violating__nets = 0`, setup/hold > 0 at all 9 corners, and
0 max-slew/cap/fanout violations. Then run the GLS:
`bash $PROJ/scripts/sim_gls.sh <tag> nl > $PROJ/logs/sim_gls_<tag>.log` must give the same RESULT as the RTL.

**3.8 Look at it.** Render (`render_layout.py`) and read the PNG; plot a waveform (`plot_vcd.py`).
Looking catches empty rows, pins on one edge or a PDN surprise. LibreLane also writes
`final/render/<design>.png`.

**3.9 Report.** `python3 scripts/report_data.py <tag>` → `report/data/bundle.json`, then build on the
Windows side (TeX Live, Python with matplotlib and PyMuPDF) from `assets/report_template/`:
`plots.py` → `gen_tex.py` (fills `main_template.tex` and **asserts every claim the prose makes**) →
`pdflatex` ×2 → `render_pages.py` to proofread the pages. Details and checks: `references/report.md`.
Keep a `PROCESS_LOG.md` with the iteration table, causes and fixes as you go.

**3.10 Deliver.** The project stays in `/foss/designs/<proj>`: GDS/LEF/LIB/SDF/SPEF in
`librelane/runs/<tag>/final/`. Write a `README.md` with the rerun commands. Deliver the PDF to the user. State open issues honestly: I/O-limited paths, default-activity power, unit-delay GLS.

## 4. When something fails

Debug in this order, because each step is cheaper than the next:
1. The tool's message → `references/troubleshooting.md` (LibreLane, Yosys, OpenROAD, Magic, Netgen,
   Icarus, Verilator, LaTeX messages and their causes).
2. Timing, slew or fanout → `diag_timing.py` before touching the config. It names the cell type behind
   the problem, which tells you whether to change the cell set, the repair settings or the RTL.
3. Functional mismatch in GLS but not RTL → X-propagation from a flop without reset, a `initial` block,
   or a race in the testbench (drive inputs on the falling edge, as the example does).
4. DRC/LVS → `runs/<tag>/*-magic-drc/reports/`, `*-netgen-lvs/netgen-lvs.log`. With standard cells these
   are rare; suspect a macro, a manual PDN edit or a pin placement override.
Fix the source (RTL, config, script), not a generated file, so the fix survives the next run.

## 5. Reference result (sanity check)

UART (`examples/uart/`), sky130A `sky130_fd_sc_hd`, 100 MHz, LibreLane 3.1.0.dev6, run 7:
213.1 × 223.9 µm, 2140 cells (401 flip-flops), 51.2 % utilization; setup WNS +1.149 ns (max_ss_100C_1v60),
hold +0.111 ns (min_ff_n40C_1v95), reg-to-reg ≥ 1.83 ns; 0 slew/cap/fanout violations; Magic and KLayout
DRC 0, LVS unique match, XOR 0, antenna 0; 4.89 mW at nom_tt (default activity); 152/152 checks on RTL and
GLS. Synthesis: 1085 cells, 16 337 µm², 69 % sequential. Flow time ≈ 3.0 min (78 steps, 8 threads).
A rerun of the example with the kit template config should land within a few percent of these numbers.
If it doesn't, suspect the LibreLane/PDK version before the design.

## Files in this skill

- `references/librelane.md`: invocation, config variables that matter, corners, step list, run layout, partial runs, opening results.
- `references/timing-closure.md`: diagnosis recipes, the knob order, the UART iteration history with evidence.
- `references/verification.md`: testbench structure, lint, GLS with cell models, tolerance sweeps, VCD plotting.
- `references/rtl-guidelines.md`: synthesizable style for Yosys/Verilator/sky130 and the reasons.
- `references/troubleshooting.md`: error messages → meaning → fix.
- `references/report.md`: report build, data-filled template, proofreading and number checks.
- MCP server, install, container and data-transfer details: the **iic-osic-tools** skill
  (`references/container-and-mcp.md`, `scripts/decode_screenshot.py`).
- `scripts/kit/`: project kit (env.sh, config template, scripts) to deploy into the container.
- `assets/report_template/`: `main_template.tex`, `gen_tex.py`, `plots.py`, `render_pages.py` (UART report; adapt the prose).
- `examples/uart/`: RTL, testbench, final config, iteration history, README and process log of the reference design.
