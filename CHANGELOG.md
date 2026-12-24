# Changelog

## 3.2.1 (2026-12-24): fixes, README figures and a citation file
- `CITATION.cff`: GitHub shows "Cite this repository", and Zenodo reads it when it archives a release.
- `study_update` answers with the known points judged by the new specs. It used to print the old verdict above the new table,
  and `sim_wait` with `until="specs_met"` could return on it.
- Result tables with more than 14 metrics name the ones they leave out.
- `launch_gui` opens Qt programs such as KLayout on the container's X display when WSLg sets `WAYLAND_DISPLAY`. They went to the
  Wayland desktop, and `screenshot` was black.
- Installer: updating `~/.iic-osic-mcp` works when it has local changes (they go to `git stash`); it used to stay on the old
  version. A running container is preferred to starting a second one. `--client none` copies the server, as documented.
  `--dry-run` leaves the clone alone. A failed container setup gives exit code 1. Docker warnings (Windows PowerShell 5.1),
  UTF-8 output on Windows and JSON configs with a BOM no longer break it.
- README: the text diagram is now a figure (`docs/assets/make_architecture.py` draws it), and a Credits section names the
  projects whose programs the MCP tools run. `THIRD_PARTY_NOTICES.md` names the IIC-OSIC-TOOLS authors and the imported packages.
- New example `docs/examples/sim-daemon`: a recorded sizing search and corner check with the simulation manager, and two README figures,
  how the manager works and the recorded results (`docs/assets/make_daemon_figure.py`).
- `tests/test_search.py` runs one math thread per worker: 22 s instead of more than 10 minutes on 28 cores.

## 3.2.0 (2026-12-23): background simulations and automatic sizing
- A simulation manager in the container: `sim_submit` queues any number of runs (parameter sets, corners) and returns at
  once, `sim_wait` returns when they finish, `sim_status`, `sim_results`, `sim_stop`. Runs go in parallel up to the CPU and
  memory limit, one thread each, in turns between agents. Every run is its own process: results survive a crash of the
  manager, and interrupted runs are repeated after a restart of the container.
- The first call starts the manager. If it cannot start, runs are launched directly within the same limits.
- `study_start`, `study_status`, `study_update`: search for sizes that meet the specs in the worst corner, then improve an
  objective. Methods: random exploration, Bayesian (one model per metric), CMA-ES, local tuning with sensitivities, and `auto`,
  which chains them and compares topologies.
- `ngspice_run` now evaluates the `.meas` lines of every analysis. ngspice itself drops all but those of the last one,
  without a message.
- The plugin declares its MCP server in `plugin.json` instead of `.mcp.json`. Opening this repository in Claude Code
  no longer replaces an installed `iic-osic-tools` server with an entry that only works inside a plugin.
- New skill `iic-osic-sim-daemon`. New environment variables: `IIC_SIM_SLOTS`, `IIC_SIM_DIR`, `IIC_WAIT_S`, `IIC_AGENT`.

## 3.1.0 (2026-12-23): 29 more native tools and a catalog of the image
- Orientation: `tool_guide` searches a catalog of the programs installed in IIC-OSIC-TOOLS 2026.11, with command lines
  that were run in the container and the pitfalls found; `pdk_info` reads model includes, devices, cells, layers and
  corners from the installed PDK.
- Analog: `gmid_lookup`, `op_report`, `measure_waveform`, `xyce_run`, `veriloga_compile`.
- Layout: `klayout_lvs` (all six PDKs), `gdscheck_drc`, `kpex_extract`, `erc_check`, `gds_diff`, `gds_fill`,
  `macro_export`.
- Digital: `sv_lint`, `cocotb_run`, `vhdl_sim`, `coverage_report`, `formal_verify`, `equiv_check`, `cdc_check`,
  `hdl_convert`, `sta_run`, `fpga_build`, `riscv_run`.
- RF: `sparam_report`, `fit_lumped`, `inductance_extract`, `capacitance_extract`.
- The checks say when they checked nothing (no assertion, no constraint, no converged result) instead of passing.
- The container half is split into `server/eda_*.py`; the server copies them to `/tmp/iic_mcp/eda_<hash>/`. The
  installer, `package_skill.py` and the plugin ship all of them and `tool_catalog.json`.
- `parasitic_report`: a misspelled net or a netlist without parasitics is an error now; both used to end in
  "all listed pairs within tolerance". It also reads KLayout-PEX netlists.
- `layout_render`: the layer filter works with layer names on gf180mcu. The server's instructions name the usual
  tool chains.
- Behaviour found while testing: the IHP KLayout LVS deck silently drops circuits with `X` device calls; the sky130
  deck matches swapped pin labels; the FasterCap Galerkin scheme is unreliable on thin gaps; OpenSTA exits normally
  when nothing is constrained; ngspice starts 8 threads per process in this image.
- `tests/test_native_tools.py`: live tests through the real MCP server, a good and a broken input for most tools.

## 3.0.0 (2026-12-15): native EDA tools
- MCP server 3.0.0 with 16 native tools, so agents call the EDA programs directly instead of writing
  wrapper scripts: `xschem_netlist`, `xschem_export`, `ngspice_run`, `plot_waveforms`, `magic_drc`,
  `magic_extract`, `netgen_lvs`, `parasitic_report`, `klayout_drc`, `layout_render`, `layout_info`,
  `verilog_lint`, `verilog_sim`, `yosys_synth`, `librelane_run`, `librelane_report`. Each runs one
  program in batch mode and returns a parsed digest (plus a PNG for exports, plots and renders);
  long ones take `background=true` and run as jobs.
- The work happens in `server/eda_helper.py`, which the server copies into the container on first
  use (`/tmp/iic_mcp/eda_helper_<hash>.py`, content-addressed, so updates take effect at once). The
  host side still only runs `docker ps / inspect / exec`. The installer, `package_skill.py` and the
  Claude Code plugin ship both files.
- Behaviour found while testing against IIC-OSIC-TOOLS 2026.11: `ngspice -b -r` refuses `.meas`, and
  batch mode without `-r` aborts analyses that save nothing, so `ngspice_run` wraps netlists without
  `.control` in one that runs, prints the measurements and writes every plot to one raw file; xschem
  only exports pictures with an X display, so `xschem_export` starts a private Xvfb; magic reports
  DRC boxes in internal units, converted with `cif scale out`; netgen's `-json` goes after the report
  name; Yosys needs `read_liberty -lib` for `check` to see cell outputs.
- KLayout DRC decks per PDK: sky130A `sky130A_mr.drc`, gf180mcu `gf180mcu.drc`, IHP sg13g2 /
  sg13cmos5l `run_drc.py`; results parsed from the `.lyrdb`.
- New skill references: `native-tools.md` (arguments, outputs, analog and digital chains) and
  `analog-layout-guide.md` (matching levels, Pelgrom, common-centroid rules, dummies, WPE/LOD,
  passives, symmetric routing, guard rings and latch-up, EM and IR drop, antenna, floorplan; plus a
  verification checklist mapping each check to a native tool and red flags that survive DRC/LVS).
- CI checks every native tool in the tool list and runs the helper's offline parts.

## 2.0.1 (2026-12-11)
- `install.ps1`: the Python check failed on every Python under Windows PowerShell 5.1 (the default
  `powershell.exe`, used by `irm | iex`), because 5.1 mangles double quotes inside arguments to native
  programs. The probe no longer contains quotes and no longer stops on stderr. Store-installed Python
  (WindowsApps alias) is accepted; the Store stub is still skipped because it can't run the probe.
- `setup.py`: `claude mcp add` failed with "Invalid environment variable format: iic-osic-tools"
  whenever an env var was set, because `-e` takes several pairs and swallowed the server name. The
  command (and `--print-config`) now puts `--transport stdio` between the env pairs and the name.
- Installer messages and prompts in Chinese: `--lang zh` (`install.sh`, `setup.py`), `-Lang zh`
  (`install.ps1`), or `IIC_LANG=zh`; without them the system language decides. "是" counts as yes.
  `install.ps1` stays pure ASCII (Chinese stored as `\uXXXX`) so Windows PowerShell 5.1 reads it
  correctly. The official IIC-OSIC-TOOLS installer's own prompts stay English.
- SKILL.md descriptions are quoted: two contained ": ", which strict YAML parsers (pi, the JS `yaml`
  library) reject with "Nested mappings are not allowed in compact mappings". CI parses them as YAML now.
- `setup.py` registers the MCP server with pi (`~/.pi/agent/mcp.json`), omp (`~/.omp/agent/mcp.json`)
  and dsh (`dsh-mcp-client` entry in `~/.dsh/profiles/<profile>/cordis.patch.yml`, managed block, plus
  `dsh plugin add`), next to Claude Desktop and Claude Code (`--client desktop,code,pi,omp,dsh|auto|all|none`,
  `--dsh-profile`). Skills go to `~/.agents/skills` and/or tool folders (`--skills-to
  agents,claude,pi,omp,dsh,codex`, `--skills-path DIR`); the interactive mode asks for both lists.
  `--print-config` adds the pi, omp and dsh entries.

## 2.0.0 (2026-12-10): generic IIC-OSIC-TOOLS MCP
- Repository reframed from one analog skill into a generic MCP connection to IIC-OSIC-TOOLS for
  analog, digital and mixed-signal design on all bundled open PDKs; renamed `iic-osic-mcp`.
- MCP server 2.0.0, moved to `server/`: new tools `environment`, `start_job`/`job_status`/`stop_job`
  (detached jobs with logs, process-group stop), `read_file`, `view_image`; `pdk=`/`std_cell_library=`
  on command tools (same effect as `sak-pdk`, verified by `$PDK` because the upstream script's exit
  status is meaningless); `IIC_PDK`, `IIC_MATCH`, `IIC_QUIET` (drops the `[INFO] Final PATH` banner);
  `write_file append`; `--check` and `--version`.
- New generic skill `iic-osic-tools`: MCP usage, PDK table and per-PDK ngspice includes simulated on
  2026.11 (sky130A, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l), generic analog flow, digital flow with
  LibreLane (`--manual-pdk`, checked RTL-to-GDS on sky130A), mixed-signal integration, troubleshooting.
- `iic-osic-analog-flow` is now the example flow; the telescopic FD OTA walkthrough is in
  `docs/examples/telescopic-ota/`. Container/MCP reference and `decode_screenshot.py` moved to the
  generic skill.
- Installers: one-line `install/install.sh` and `install/install.ps1` (quick, or interactive), core
  `install/setup.py` (prerequisite check with hand-off to the official IIC-OSIC-TOOLS installer, image
  pull, container create/start with upstream names, Claude Desktop config merge, `claude mcp add`,
  skill packaging/installation, kit deployment, self-check, `--dry-run`). `install_mcp.py` removed.
- Works with any MCP client: README written for a generic AI assistant, with config for Cursor,
  Windsurf, Gemini CLI, Cline, VS Code (`servers` format), OpenAI Codex (`config.toml`) and Claude;
  `setup.py --print-config` prints the entries with the user's paths filled in.
- `docs/examples/folded-cascode-opamp/`: second example page with its report PDF.
- New example skill `iic-osic-digital-flow`: Verilog RTL to sign-off-clean GDS on sky130A with
  LibreLane (kit: lint + self-checking Icarus simulation, gate-level simulation, config template,
  timing diagnosis, run comparison, layout render, VCD plots, report data and template). UART
  reference design and walkthrough in `docs/examples/uart/` with report, layout render and waveform.
  Its kit is deployed as `/foss/designs/_iic_digital_kit` by `--deploy-kits`.
- README banner (`docs/assets/banner.png`, rendered from the UART layout by `make_banner.py`).
- `THIRD_PARTY_NOTICES.md`: licensing of IIC-OSIC-TOOLS (Apache-2.0, not redistributed), the tools
  and the PDKs. LaTeX build leftovers removed from the report template.

## 1.1.0 (2026-12-09)
- Fully differential flow (`scripts/kit_fd/`): telescopic-cascode OTA with two-pair CMFB, LVT sense pairs,
  stacked cascode-bias diodes; CMFB loop gain by Middlebrook double injection; DC-servo testbenches;
  `alter`-based CMRR/PSRR/swing/ICMR; unity-magnitude capacitive-loop transients; Monte Carlo of offset, CMRR, PSRR,
  output-CM error; optimizer that screens candidates at extreme corners and checks the CMFB loop.
- Second reference design `examples/tele_ota/` (schematic → RC: A0 82.8 → 82.9 dB, GBW 87.0 → 84.9 MHz).
- Layout: LVT gencells, symmetric FD output pins, `MAX_SUPPLY_EXTRA`, `layout_flow.sh`, `run_pex.sh`.
- MCP server 1.1.0: starts a headless Xvfb when the container has no X server on the target display
  (WSLg/"xserver" mode); notes that windows need a moment before a screenshot.
- `new_project.sh` handles both templates; FD report template with data-filled text (`gen_tex.py`).
- New references: `fully-differential.md`, `distribution.md`; many new troubleshooting entries.
- Repository packaging: Claude Code plugin + marketplace, install scripts, CI.
- FD `sims.py`: `GAIN_CL` reported as vod/vid (+1 for the capacitive test loop; was sign-flipped);
  `CM_DISTURB` measured from the pre-step output CM.
- FD report: `gen_tex.py` also fills the project README from the same data; robustness figure merges PVT
  and Monte Carlo panels; more claims asserted (CMFB headroom, k·gm_c, plural forms).

## 1.0.0
- Single-ended folded-cascode flow and reference design `examples/fc_opamp/`.
