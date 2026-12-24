---
name: iic-osic-tools
description: "Drive the open-source IC design tools in the user's IIC-OSIC-TOOLS Docker container through the iic-osic-tools MCP server (53 native tools such as pdk_info, gmid_lookup, ngspice_run, op_report, measure_waveform, klayout_drc, klayout_lvs, magic_extract, layout_render, verilog_sim, cocotb_run, formal_verify, equiv_check, sta_run, librelane_run, plus run_command and jobs) for agentic analog, digital, RF and mixed-signal IC design on open PDKs (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, ics55, asap7). Covers PDK selection, simulation, layout and analog layout practice with a checklist for judging a layout, DRC, LVS, parasitic extraction, RTL simulation, synthesis and LibreLane RTL-to-GDS. Use it whenever the user mentions IIC-OSIC-TOOLS, an open PDK or one of these tools, asks to design, simulate, lay out or verify a circuit or chip with open-source tools, or needs the MCP connection set up. Sizing and sweeps: iic-osic-sim-daemon. Examples: iic-osic-analog-flow, iic-osic-digital-flow."
---

# Open-source IC design in IIC-OSIC-TOOLS via MCP

[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) (JKU Linz, Apache-2.0) is one Docker
image with the open-source IC tool chain and the open PDKs. The `iic-osic-tools` MCP server on the
user's machine gives you a shell in that container. Everything runs there; the user's designs folder
on the host is `/foss/designs` inside it and persists.

## 0. Connect and look around

The tools appear as `…iic-osic-tools__<tool>` (in a cloud session linked to the user's PC:
`mcp__remote-devices__iic-osic-tools__*`, often deferred: load them with one ToolSearch
`select:` call listing every tool you need).

1. Call `environment` first. It returns the container, image version, the active PDK and
   standard-cell library, the installed PDKs, which tools exist, cores/memory, whether an X display
   is up, and what is already in `/foss/designs`. Don't recreate projects that exist.
2. If the tools are missing, the server is not installed or not running: see
   `references/container-and-mcp.md` (one-line installers, manual config, Claude Code plugin).
   Don't fall back to typing into the noVNC page: never enter the VNC password, and terminals there
   can't be driven through computer use.
3. If `environment` says no container runs, ask the user to start it (re-run the installer,
   `start_vnc.sh`/`start_vnc.bat`, or `docker start <name>`); you can't start it from the MCP.

## 1. The tools and how to use them

| tool | use it for | notes |
|---|---|---|
| `environment(pdk?)` | session start, after a container restart | cheap |
| `run_command(command, workdir?, timeout_s?, pdk?, std_cell_library?)` | anything that finishes in < ~2 min | login shell; output clipped to 30 kB; relays may time out at ~140 s whatever `timeout_s` says |
| `start_job(name, command, workdir?, pdk?)` | LibreLane runs, anything long (simulations: `sim_submit`) | command stored verbatim in a script (no extra quoting); log `/foss/designs/.mcp_jobs/<name>/log.txt` ends with `DONE rc=N` |
| `job_status(name?, tail_lines?)` | poll a job; list all jobs | `running` / `done rc=N` / `died` (container restarted or host slept) |
| `stop_job(name)` | kill a job's whole process group | |
| `write_file(path, content, append?)` | sources, netlists, configs, scripts | relative paths are under `/foss/designs`; text only |
| `read_file(path, start_line?, max_lines?)` | reports, logs, netlists | refuses binaries |
| `view_image(path, max_width?)` | plots, layout renders, waveforms you rendered to PNG | PNG/JPEG/GIF/WebP; others converted |
| `launch_gui(command, workdir?, pdk?)` | *showing* xschem, KLayout, magic, GTKWave | detached; a headless Xvfb is started if needed |
| `screenshot()` | capture that display | wait 1–2 s after `launch_gui` |

**Native EDA tools (server 3.2).** Prefer these over hand-written scripts: each runs one program
in batch mode and returns a parsed digest, and pictures where useful. All take `workdir`, `pdk`,
`std_cell_library`; the long ones take `background=true` (runs as a job). Details, argument lists,
full analog/digital chains and how to read the verdicts: `references/native-tools.md`.

| stage | tools |
|---|---|
| orientation | `tool_guide` (which of the installed programs fits, with a tested command), `pdk_info` (model includes, devices, cells, layers, corners: look up, don't guess) |
| sizing | `gmid_lookup` (gm/Id tables, simulated W and fingers for a gm or current) |
| schematic | `xschem_netlist` (simulation or LVS netlist), `xschem_export` (PNG/SVG/PDF) |
| simulation | `ngspice_run` (errors, every `.meas`, raw file with all plots), `xyce_run` (cross-check, harmonic balance), `op_report` (region and margin of every transistor), `measure_waveform` (gain, GBW, PM, settling, jitter, THD, noise), `plot_waveforms` (raw/VCD/CSV → PNG, `db()`, `ph()`, `a-b`), `veriloga_compile` |
| many simulations | `sim_submit`, `sim_wait`, `sim_status`, `sim_results`, `sim_stop` (background queue, parallel, calls you back), `study_start`, `study_status`, `study_update` (automatic sizing to specs): skill `iic-osic-sim-daemon` |
| layout checks | `klayout_drc` (PDK sign-off decks), `magic_drc`, `gdscheck_drc` (fast), `layout_render`, `layout_info`, `gds_diff` |
| LVS / PEX / ERC | `magic_extract` (lvs / pex / rcx) + `netgen_lvs`, `klayout_lvs` (IHP, gf180, ics55, asap7), `erc_check`, `parasitic_report` (per-net C, matched-pair symmetry), `kpex_extract` |
| block to chip | `macro_export` (LEF, blackbox, liberty for LibreLane), `gds_fill` |
| RTL | `verilog_lint`, `sv_lint`, `verilog_sim` (RTL or gate-level), `cocotb_run`, `vhdl_sim`, `coverage_report`, `formal_verify`, `cdc_check`, `hdl_convert`, `riscv_run` |
| implementation | `yosys_synth`, `equiv_check`, `librelane_run`, `librelane_report`, `sta_run`, `fpga_build` |
| RF | `sparam_report`, `fit_lumped`, `inductance_extract`, `capacitance_extract` |

If they are not in the tool list, the user's server is older: use `run_command` with the commands in
the flow references and suggest re-running the installer.

`NOTHING WAS PROVEN`, `INVALID`, `UNPROVEN`, `not converged` in a result mean there is no verdict: fix
the setup, never report it as a pass.

Ground rules, each learned the hard way:
1. **PDK per call.** The container default is usually `ihp-sg13g2` (and `$DESIGNS/.designinit` may
   override it). Pass `pdk=` on every call that depends on it, or source a project `env.sh` at the
   top of the command. `pdk=` does exactly what `sak-pdk` does (sets `PDK PDKPATH
   STD_CELL_LIBRARY SPICE_USERINIT_DIR KLAYOUT_PATH`, and `GF_PDK_OPTION` for gf180).
2. **Long work goes through `start_job`** (simulations: `sim_submit`, which queues them and calls you back), then `job_status` every 20–60 s (inside one
   `run_command` you may also loop: `for i in $(seq 1 20); do grep -q DONE log && break; sleep 5; done`).
   A `run_command` that timed out may still be running: check `pgrep -af '[n]gspice'` before
   starting it again. Jobs die if the container restarts or the PC sleeps; after a pause, check
   `DONE rc=0` and that the expected outputs are complete before using results.
3. **Print summaries, not raw data.** Grep metrics, `tail` logs, write small Python that parses
   `.raw`/`.csv`/`metrics.json` and prints a table.
4. **You can't click or type in GUIs.** Use them only to show results, then close what you opened.
   Kill by name and cmdline, never `pkill -f <pattern>` that also matches your own command line
   (it kills your shell, exit 143).
5. **Keep a local copy of files you write** when they are long, and send later changes as small
   patch scripts (asserted exact-string replacements) rather than re-sending whole files.
6. **Getting results to the user.** Files stay in their designs folder (tell them the path). To show
   you a plot or layout, render a PNG in the container and `view_image` it. For other binaries,
   see the screenshot data channel in `references/container-and-mcp.md`.
7. **No LaTeX in the container, and no root.** Build reports on your side; don't try to install
   system packages in the container (`pip install --user` works for Python packages).

## 2. Pick the PDK

| PDK | node / VDD | use for | default std cells | analog devices (examples) |
|---|---|---|---|---|
| `sky130A` | 130 nm, 1.8 V (+ 3.3/5 V devices) | analog, digital, mixed; biggest community | `sky130_fd_sc_hd` | `sky130_fd_pr__nfet_01v8`, `__pfet_01v8`, `_lvt`, `__res_xhigh_po`, `__cap_mim_m3_1` |
| `gf180mcuD` | 180 nm, 3.3/5/6 V | analog with headroom, higher voltage, digital | `gf180mcu_fd_sc_mcu7t5v0` | `nfet_03v3`, `pfet_03v3`, `nfet_06v0` |
| `ihp-sg13g2` | 130 nm SiGe BiCMOS, 1.2/3.3 V | RF/mm-wave (HBT), analog, digital; free MPW tapeouts | `sg13g2_stdcell` | `sg13_lv_nmos`, `sg13_lv_pmos`, `sg13_hv_nmos`, `npn13G2` |
| `ihp-sg13cmos5l` | IHP 130 nm CMOS-only variant | CMOS analog/digital | `sg13cmos5l_stdcell` | as sg13g2 MOS |
| `ics55` | 55 nm, digital only, no SPICE models | digital RTL-to-GDS; education/research tapeouts only | `ICsprout55_SC9T_BASIC_SVT` | none |
| `asap7` | 7 nm FinFET, predictive, not manufacturable | digital research, teaching | `asap7sc7p5t` | BSIM-CMG via OSDI |

Ask the user if the PDK is genuinely open; otherwise sky130A for general analog/mixed work, ihp-sg13g2
when they target an IHP shuttle or need HBTs, gf180mcuD for > 1.8 V headroom. Model includes, setup
files and per-PDK pitfalls: `references/pdks.md`.

## 3. Flows

Use a task list for anything multi-step. Keep every project in `/foss/designs/<project>` with a
small `env.sh` (sets `PROJ`, runs `source sak-pdk-script.sh <pdk>`, plus tool setup files) and a
`README.md` of rerun commands. Fix specifications up front and tell the user what you assumed.

**Analog / custom** (`references/analog-flow.md`):
specs → device characterization and sizing (gm/Id; `gmid_lookup`) → schematic (xschem;
`xschem_netlist`) → ngspice/Xyce simulation (OP with `op_report` first, then AC, noise, transient,
corners, Monte Carlo; `ngspice_run`, `measure_waveform`, `plot_waveforms`) → layout (magic scripted or KLayout PCells), following
`references/analog-layout-guide.md` (matching, dummies, LDE, symmetric routing, guard rings,
EM/IR, antenna) → DRC (`magic_drc`, `klayout_drc`) → LVS (`magic_extract` + `netgen_lvs`, or
`klayout_lvs` for IHP and gf180) → PEX (`magic_extract` pex/rcx) and symmetry (`parasitic_report`) → post-layout
simulation → judge the layout with the guide's §9 checklist → report. A complete worked example with
reusable scripts: the **iic-osic-analog-flow** skill (telescopic-cascode fully differential OTA and
folded-cascode op amp in sky130A, schematic to RC-extracted verification and IEEE report).

**Digital** (`references/digital-flow.md`):
RTL (Verilog/SystemVerilog/VHDL) → lint (`verilog_lint`, `sv_lint`, `cdc_check`) → simulation
(`verilog_sim`, `cocotb_run`, `vhdl_sim`) with `coverage_report` and `formal_verify` → synthesis check
(`yosys_synth`, `equiv_check`) → LibreLane RTL-to-GDS (floorplan, placement, CTS,
routing, STA, DRC/LVS/antenna) via `start_job` → read `final/` metrics and reports → view the GDS
render.
```bash
librelane --manual-pdk --pdk "$PDK" --pdk-root "$PDK_ROOT" config.json   # inside the container
```
`--manual-pdk` matters: the container's PDKs are pre-installed, not managed by ciel. A complete
worked example with reusable scripts (lint, self-checking testbench, gate-level simulation, LibreLane
config template, timing diagnosis, multi-corner closure, report): the **iic-osic-digital-flow** skill
(UART controller in sky130A, clean at nine sign-off corners).

**Mixed-signal**: design the analog macro to a GDS + LEF + a Verilog behavioural/blackbox model,
harden the digital part with LibreLane, (`macro_export` writes the views) and integrate the macro (`MACROS` in the LibreLane config),
then run top-level DRC/LVS. For co-simulation use ngspice with digital models or a behavioural
Verilog model of the analog block in the digital testbench. Keep the macro's pins on a routing grid
and its power straps compatible with the PDN.

## 4. When something fails

1. Read the tool's message; look it up in `references/troubleshooting.md` (MCP, container, PDK and
   flow-level errors). Analog-tool specifics (ngspice, xschem, magic, netgen): the analog skill's
   troubleshooting reference.
2. Check the PDK first: `echo $PDK $STD_CELL_LIBRARY` in the same call as the failing command.
   Most "model not found" and "cell not found" errors are a wrong or default PDK.
3. Re-run the smallest failing step with full output (`… 2>&1 | tail -60`) before changing inputs.
4. Fix the generator or script, not its output, so the fix survives the next run.

## Files

- `references/native-tools.md`: the native EDA tools, their arguments and outputs, how to read verdicts, analog, layout, digital and RF chains.
- `references/analog-layout-guide.md`: how to lay out analog circuits properly (matching, common centroid, dummies, WPE/LOD, routing symmetry, guard rings, EM/IR, antenna) and a checklist for judging a layout with the native tools.
- `references/container-and-mcp.md`: install (one-line and interactive), configuration, tool behaviour, display modes, long jobs, moving files.
- `references/pdks.md`: per-PDK paths, ngspice includes (tested), device names, setup files, licences.
- `references/analog-flow.md`: generic analog commands for each step, per PDK.
- `references/digital-flow.md`: RTL simulation, synthesis, LibreLane configuration and results.
- `references/troubleshooting.md`: MCP, container and flow-level errors.
- `scripts/decode_screenshot.py`: decodes data shown on screen by `show_data.py` (screenshot channel).
- Worked examples: the **iic-osic-analog-flow** and **iic-osic-digital-flow** skills.
