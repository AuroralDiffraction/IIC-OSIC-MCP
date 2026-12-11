# Changelog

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
