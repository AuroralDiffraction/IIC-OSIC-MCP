<p align="center">
  <img src="docs/assets/banner.png" alt="IIC-OSIC-MCP: AI agents that design chips with open-source EDA, end to end" width="100%">
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://auroraldiffraction.github.io/projects/iic-osic-mcp/page.html"><b>Landing page</b></a> ·
  <a href="#quick-install">Quick install</a> ·
  <a href="#connecting-other-ai-tools">Other AI tools</a> ·
  <a href="#example-workflows">Examples</a>
</p>

# IIC-OSIC-MCP

An MCP server and agent skills that connect an AI assistant directly to the
[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) container (a ready-made Docker image,
maintained by the Institute for Integrated Circuits at JKU Linz, that bundles the open-source IC design
tools together with the open PDKs, so the whole chip-design tool chain runs from one container on
Windows, macOS or Linux, with a VNC desktop and your designs folder mounted inside). The agent can
then run **agentic, full-workflow analog, digital and mixed-signal IC design** on open-source tools
with open PDKs:

- **PDKs:** SkyWater **sky130A**, GlobalFoundries **gf180mcuD**, IHP **ihp-sg13g2** and
  **ihp-sg13cmos5l**, ICsprout **ics55** (digital), ASAP7 (predictive)
- **Analog/custom:** xschem, ngspice, Xyce, Qucs-S, magic, KLayout, netgen, OpenVAF
- **Digital:** Icarus Verilog, Verilator, cocotb, Yosys, LibreLane/OpenROAD, OpenSTA

The agent sizes and simulates circuits, writes RTL and testbenches, hardens designs from RTL to GDS,
lays out and verifies cells (DRC, LVS, PEX), re-simulates post-layout, looks at plots and layouts,
and writes up the results, all inside your own container. Any AI tool that speaks the
[Model Context Protocol](https://modelcontextprotocol.io) over stdio can use it.

```
AI assistant / coding agent (any MCP client)
   │  MCP: 53 native EDA tools  pdk_info · gmid_lookup · ngspice_run · op_report · measure_waveform
   │       klayout_drc · klayout_lvs · magic_extract · parasitic_report · layout_render · macro_export
   │       verilog_sim · cocotb_run · formal_verify · equiv_check · yosys_synth · librelane_run · sta_run …
   │       sim_submit · sim_wait · study_start   background simulations, automatic sizing
   │       shell + files       environment · run_command · start_job · job_status
   │       write_file · read_file · view_image · launch_gui · screenshot
   ▼
server/iic_osic_mcp.py   stdio, Python standard library only; runs only docker ps / inspect / exec
server/eda_*.py          copied into the container: drive each tool in batch mode, parse its output
   ▼
IIC-OSIC-TOOLS container   /foss/designs = your designs folder   /foss/pdks = open PDKs
```

## Quick install

One line. It checks for Python and Docker (and offers the official IIC-OSIC-TOOLS prerequisites
installer if Docker is missing), pulls and starts the container, registers the MCP server with the
supported AI clients it finds, packages and installs the skills, and runs a self-check.

**Linux / macOS**
```bash
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash
```
**Windows (PowerShell)**
```powershell
irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1 | iex
```

**Step by step** (asks about the image tag, designs folder, ports, default PDK, VNC password, which
clients to register, the skills and the example kits):
```bash
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --interactive
```
```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1))) -Interactive
```

From a clone, the same thing: `python install/setup.py [--interactive]`. Useful options (pass them
after `bash -s --`, or with `-SetupArgs` in PowerShell):

| option | effect |
|---|---|
| `--dry-run` | show every step, change nothing |
| `--pdk sky130A` | default PDK for the container and the server (`IIC_PDK`) |
| `--tag 2026.11` | pin the image version (default `latest`) |
| `--designs PATH` | host designs folder (default `~/eda/designs`) |
| `--web-port 8080`, `--vnc-port 0` | change or disable the noVNC / VNC ports |
| `--client desktop,code,pi,omp,dsh` | AI tools to register the MCP server with: Claude Desktop, Claude Code, pi, omp (oh-my-pi), dsh (DeepSeek Harness); `auto` (default: the ones installed), `all` or `none` |
| `--skills-to agents,claude,pi,omp,dsh,codex` | skill folders (below); `auto` (default: `~/.agents/skills`, plus Claude Code's and dsh's folders if installed), `all` or `none` |
| `--skills-path DIR` | also install the skills into this folder (repeatable) |
| `--dsh-profile web` | dsh profile to register with (default `web`, else the first one) |
| `--no-container`, `--no-mcp`, `--no-skills` | skip a stage (e.g. you already run the container) |
| `--deploy-kits` | copy the analog and digital example kits into the container |
| `--engine podman` | use Podman instead of Docker |
| `--print-config` | print ready-to-paste MCP entries for other AI tools, with your paths filled in |
| `--lang zh` / `--lang en` | language of the installer's messages (default: `IIC_LANG`, then the system language) |

Restart your AI tool afterwards so it starts the MCP server.

Requirements: Docker Desktop / Docker Engine or Podman, ~20 GB free disk for the image, Python 3.8+
on the host (no packages).

### Desktop in the browser (VNC)

The container also runs a Linux desktop with the GUI tools (xschem, KLayout, magic, GTKWave, …). Open
**http://localhost:80** (or just `http://localhost`) in a browser to use it through noVNC. The default
VNC password is **`abc123`**. The installer can set your own password (`--vnc-password`, or the
step-by-step mode) and another port (`--web-port 8080`); a native VNC client can connect to
`localhost:5901`. The password is for you: the AI agent works through the MCP server and never needs it.

## Connecting other AI tools

The installer registers the server itself with **Claude Desktop** (`claude_desktop_config.json`),
**Claude Code** (`claude mcp add`), **pi** (`~/.pi/agent/mcp.json`), **omp** / oh-my-pi
(`~/.omp/agent/mcp.json`) and **dsh** / DeepSeek Harness (an `@deepseek-ai/dsh-mcp-client` entry in
`~/.dsh/profiles/<profile>/cordis.patch.yml`, plus `dsh plugin add` for that client if the `dsh` CLI is
found). It keeps the other servers in those files and writes a `.bak` copy first. Every other MCP
client takes the same three facts: **command** = a Python 3.8+ interpreter, **args** = the path to
`iic_osic_mcp.py`, optional **env** variables. Set up the container and server without registering
anything, then print entries with your real paths:

```bash
python install/setup.py --client none          # container + server copy (+ skills), no client edits
python install/setup.py --print-config         # entries for the tools below
```

The server is copied to `~/.iic-osic-mcp/server/iic_osic_mcp.py` (Windows:
`%USERPROFILE%\.iic-osic-mcp\server\iic_osic_mcp.py`). On Windows, use the full path of a real
`python.exe` (`where python`; not the Microsoft Store stub) and forward slashes or escaped backslashes.
Setting `IIC_DOCKER` to the full path of `docker` helps when the AI tool starts without Docker on its
PATH.

**Generic `mcpServers` JSON**: Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json`), Windsurf
(`~/.codeium/windsurf/mcp_config.json`), Gemini CLI (`~/.gemini/settings.json` or
`.gemini/settings.json`), Cline, Claude Desktop, and most other clients:
```json
{
  "mcpServers": {
    "iic-osic-tools": {
      "command": "python3",
      "args": ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"],
      "env": { "IIC_PDK": "sky130A" }
    }
  }
}
```

**VS Code** (GitHub Copilot agent mode; `.vscode/mcp.json` or the user `mcp.json`) uses a `servers`
object with a `type`:
```json
{
  "servers": {
    "iic-osic-tools": {
      "type": "stdio",
      "command": "python3",
      "args": ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"],
      "env": { "IIC_PDK": "sky130A" }
    }
  }
}
```

**OpenAI Codex** (CLI, IDE extension; `~/.codex/config.toml`):
```toml
[mcp_servers.iic-osic-tools]
command = "python3"
args = ["/home/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"]

[mcp_servers.iic-osic-tools.env]
IIC_PDK = "sky130A"
```
or `codex mcp add iic-osic-tools --env IIC_PDK=sky130A -- python3 ~/.iic-osic-mcp/server/iic_osic_mcp.py`.

**Claude Code**: `claude mcp add --scope user iic-osic-tools -- python3 ~/.iic-osic-mcp/server/iic_osic_mcp.py`,
or install the repository as a plugin (MCP server + skills; needs `python3` on PATH):
`/plugin marketplace add AuroralDiffraction/IIC-OSIC-MCP`, then `/plugin install iic-osic-mcp@iic-osic-mcp`.

Any other client: add a stdio server with the command and arguments above. Check the connection
without any AI tool with `python ~/.iic-osic-mcp/server/iic_osic_mcp.py --check`.

### Giving the agent the skills
The skills are plain Markdown instructions with reference files and scripts
(`skills/<name>/SKILL.md` + `references/`), in the Agent Skills folder format:
- Tools that load skills folders: the installer asks where to put them (`--skills-to`):

  | key | folder | read by |
  |---|---|---|
  | `agents` | `~/.agents/skills` | the shared Agent Skills folder: pi, omp, Codex and other agents |
  | `claude` | `~/.claude/skills` | Claude Code |
  | `pi` | `~/.pi/agent/skills` | pi only |
  | `omp` | `~/.omp/agent/skills` | omp only |
  | `dsh` | `~/.dsh/skills` | dsh |
  | `codex` | `~/.codex/skills` | Codex only |

  The default is `agents`, plus `claude` and `dsh` when those tools are installed. Pick `pi` or `omp`
  instead of `agents` only if you want the skills in that one tool: they also read `~/.agents/skills`,
  so installing to both loads every skill twice. Any other folder: `--skills-path DIR`.
- Apps that accept uploaded skills (e.g. claude.ai / Claude Desktop under Settings → Capabilities →
  Skills): upload `dist/iic-osic-tools.skill`, `dist/iic-osic-sim-daemon.skill`, `dist/iic-osic-analog-flow.skill` and
  `dist/iic-osic-digital-flow.skill` (zip files made
  by the installer or `python install/package_skill.py`).
- Tools without skill support: point your project rules or custom instructions (`AGENTS.md`,
  `.cursor/rules`, `GEMINI.md`, Copilot instructions, …) at `skills/iic-osic-tools/SKILL.md`, or paste
  its first two sections. The server also sends short usage instructions to every client when it
  connects, and its tool descriptions are self-explanatory, so it works without the skills too, just
  with fewer known pitfalls.

## Use

Ask your AI assistant, for example:
- "Check the IIC-OSIC-TOOLS environment and list the PDKs."
- "Write an 8-bit SPI slave in Verilog, verify it with cocotb, and harden it with LibreLane on
  gf180mcuD. Report area, slack and DRC/LVS."
- "Simulate a 5-transistor OTA in ihp-sg13g2 across corners and plot the gain."
- "Design a telescopic fully differential OTA in sky130A and take it to post-layout", or "Design a
  UART and harden it on sky130A at 100 MHz" (the worked examples below).

Projects live in `/foss/designs/<project>` (your designs folder), each with a README of rerun commands.

## The MCP server

**Native EDA tools.** The agent calls the tools directly instead of writing wrapper scripts. Each
one runs a program in batch mode in the container and returns a parsed digest, with a picture where
one helps. All of them take `pdk=` and `workdir=`; the long ones take `background=true`.

| tool | what it returns |
|---|---|
| `tool_guide` | which of the 100+ installed programs fits a task, with a tested command line and known pitfalls |
| `pdk_info` | model include lines, devices, standard cells, layers and corners read from the installed PDK |
| `gmid_lookup` | gm/Id tables and simulated device sizes from the PDK models |
| `xschem_netlist` / `xschem_export` | SPICE / Verilog / LVS netlist with subcircuits and messages; schematic as PNG / SVG / PDF |
| `ngspice_run` | errors, every `.meas` value (and those that printed nothing), one raw file with all plots |
| `xyce_run` / `veriloga_compile` | the same circuit in Xyce, harmonic balance; Verilog-A to OSDI |
| `op_report` | region, current, gm, gds and saturation margin of every transistor; devices in triode, floating nodes, power |
| `measure_waveform` | gain, GBW, phase margin, slew, settling, frequency, jitter, SNDR, THD, integrated noise |
| `plot_waveforms` | PNG of signals from raw / VCD / CSV, with `db()`, `ph()`, `a-b`, and min/max/last |
| `magic_drc` / `klayout_drc` / `gdscheck_drc` | violations per rule with locations; KLayout uses each PDK's sign-off deck (sky130A, gf180mcu, IHP) |
| `klayout_lvs` / `erc_check` | LVS with the PDK's KLayout deck; floating gates, supply shorts, wrong bulk ties, overvoltage |
| `magic_extract` / `netgen_lvs` | LVS, C or RC-extracted netlists; MATCH / MISMATCH with device and net counts and mismatch context |
| `parasitic_report` | capacitance per net, largest couplings, symmetry of matched pairs (outp/outn) and what breaks it |
| `kpex_extract` | a second extraction (2.5D or field solver) to check magic against |
| `layout_render` / `layout_info` | layout PNG with PDK layer colours (layer filter, zoom region); cells, size, layers, pin labels |
| `gds_diff` / `gds_fill` / `macro_export` | what an edit changed, per layer; density fill; LEF, blackbox and liberty of an analog block for LibreLane |
| `verilog_lint` / `sv_lint` / `cdc_check` | Verilator, slang and verible findings by type; every clock-domain crossing, synchronized or not |
| `verilog_sim` / `cocotb_run` / `vhdl_sim` | PASS/FAIL verdict with the failing check and its time; Icarus (RTL or gate-level), Verilator, GHDL, NVC |
| `coverage_report` / `formal_verify` | lines and branches never executed; assertions proven or refuted with a counterexample |
| `hdl_convert` / `riscv_run` | SystemVerilog, VHDL, Veryl to Verilog-2005; C programs on a RISC-V simulator or as a memory image |
| `yosys_synth` | area and cell statistics against the PDK's typical liberty |
| `equiv_check` / `sta_run` | netlist proven equal to the RTL; slack, fmax and worst paths at several corners |
| `fpga_build` | bitstream, fit and fmax for iCE40 and ECP5 |
| `librelane_run` / `librelane_report` | RTL-to-GDS as a job; per-corner slack, slew/cap/fanout, antenna, DRC/LVS/XOR, verdict, render |
| `sparam_report` / `fit_lumped` | Touchstone checks and plots; S-parameters to a SPICE subcircuit |
| `inductance_extract` / `capacitance_extract` | R, L, Q and coupling (FastHenry); 3D capacitance matrix (FasterCap) |

Shell and file tools for everything else:

| tool | purpose |
|---|---|
| `environment` | container, image version, active/installed PDKs, tools, cores, display mode, existing projects |
| `run_command` | bash in the container (login shell), with optional `pdk=` switch; output clipped to 30 kB |
| `start_job` / `job_status` / `stop_job` | long runs (LibreLane, corners, Monte Carlo, post-layout sims) detached with logs |
| `write_file` / `read_file` | text files in, text files out (line ranges) |
| `view_image` | return a PNG/JPEG/SVG from the container (plots, layout renders, LibreLane `final/render`) |
| `launch_gui` / `screenshot` | show xschem, KLayout, magic, GTKWave on the VNC desktop or a headless Xvfb |

Configuration by environment variables (`IIC_CONTAINER`, `IIC_PDK`, `IIC_DOCKER`, `IIC_WORKDIR`,
`IIC_DISPLAY`, …): see
[`skills/iic-osic-tools/references/container-and-mcp.md`](skills/iic-osic-tools/references/container-and-mcp.md).

Safety: on the host the server only runs `docker ps`, `docker inspect` and `docker exec` into the one
matching container. The agent never needs, and should never type, the VNC password.

## Skills

| skill | what it holds |
|---|---|
| [`iic-osic-tools`](skills/iic-osic-tools/SKILL.md) | generic: using the MCP tools (native tool reference), PDK selection and per-PDK model includes (tested on 2026.11), analog and digital flow recipes, LibreLane, mixed-signal integration, an **analog layout guide** (matching, common centroid, dummies, WPE/LOD, symmetric routing, guard rings, EM/IR, antenna) with a checklist for judging a layout, troubleshooting |
| [`iic-osic-sim-daemon`](skills/iic-osic-sim-daemon/SKILL.md) | many simulations in the background and automatic sizing: sweeps, corners, parameter ranges, search methods, judging the result, several agents, what to do when the connection fails |
| [`iic-osic-analog-flow`](skills/iic-osic-analog-flow/SKILL.md) | **example analog flow**: op amps and OTAs in sky130A from gm/Id sizing to RC-extracted verification and an IEEE report, with debugged kit scripts (design, simulation suite, schematic generator, layout generator with router, diagnostics, report templates) |
| [`iic-osic-digital-flow`](skills/iic-osic-digital-flow/SKILL.md) | **example digital flow**: Verilog RTL to sign-off-clean GDS in sky130A with LibreLane, with debugged kit scripts (lint + self-checking simulation, gate-level simulation, config template, timing diagnosis, multi-corner closure, layout render, VCD plots, report template) |

## Example workflows

The example skills and their report tooling are included as worked examples. Each design was taken
through the whole flow and written up in an IEEE-style report by the AI agent.

### Digital: UART controller, RTL to GDS

<img src="docs/examples/uart/uart_layout.jpg" align="right" width="230" alt="UART layout">

A UART with a 16-bit baud divisor, 16-deep FIFOs, parity and stop-bit options, hardened on sky130A at
100 MHz with LibreLane in seven flow runs: 213.1 × 223.9 µm, 2140 cells, setup slack +1.149 ns and
hold +0.111 ns across all nine sign-off corners, no slew/cap/fanout violations, DRC/LVS/XOR/antenna
clean, 152/152 checks on RTL and on the post-route gate-level netlist. Walkthrough, including how
timing closed run by run: [`docs/examples/uart/`](docs/examples/uart/README.md); report:
[`uart_report.pdf`](docs/examples/uart/uart_report.pdf).

<br clear="right">

### Analog: OTAs from gm/Id sizing to post-layout

**Telescopic-cascode fully differential OTA with CMFB** (27 devices, sky130A): walkthrough of every
stage, the MCP calls behind it and how the design converged in
[`docs/examples/telescopic-ota/`](docs/examples/telescopic-ota/README.md);
report: [`tele_ota_report.pdf`](docs/examples/telescopic-ota/tele_ota_report.pdf).

| | schematic | RC-extracted |
|---|---|---|
| A0 | 82.8 dB | 82.9 dB |
| GBW (2 pF per output) | 87.0 MHz | 84.9 MHz |
| phase margin | 80.7° | 80.2° |
| power | 342 µW | 338 µW |
| offset σ (200-run Monte Carlo) | 1.16 mV | 1.18 mV |
| verification | 45 PVT corners, CMFB loop gain | DRC 0, LVS match, 45 corners, Monte Carlo |

**Single-ended folded-cascode op amp** (20 devices, sky130A):
[`docs/examples/folded-cascode-opamp/`](docs/examples/folded-cascode-opamp/README.md);
report: [`fc_opamp_report.pdf`](docs/examples/folded-cascode-opamp/fc_opamp_report.pdf).
Schematic → RC: A0 76.1 → 76.1 dB, GBW 49.4 → 48.6 MHz, PM 72.8° → 71.6°, about 390 µW,
DRC 0, LVS match.

## Repository layout
```
server/iic_osic_mcp.py         the MCP server
server/eda_*.py                container side of the native EDA tools (copied in on first use)
server/tool_catalog.json       catalog of the installed programs behind tool_guide
tests/                         live tests of the native tools (need a running container)
install/                       install.sh, install.ps1 (one-line), setup.py (quick / --interactive /
                               --print-config), package_skill.py, deploy_kit.py
skills/iic-osic-tools/         generic skill (+ references: native tools, container, PDKs, analog, layout guide, digital, troubleshooting)
skills/iic-osic-sim-daemon/    background simulations and automatic sizing
skills/iic-osic-analog-flow/   example analog flow (kits, report templates, reference designs)
skills/iic-osic-digital-flow/  example digital flow (kit, report template, UART reference design)
docs/examples/                 uart/, telescopic-ota/, folded-cascode-opamp/: walkthroughs and reports
docs/assets/                   README banner (make_banner.py renders it from the UART layout)
.claude-plugin/                Claude Code plugin + marketplace manifests
```

## Licensing
This repository is MIT-licensed (`LICENSE`). IIC-OSIC-TOOLS is Apache-2.0 (JKU Linz). It isn't
redistributed here: the installers pull the published image and can run the official installer.
sky130, gf180mcu and the IHP PDKs are Apache-2.0; ics55 is limited to education/research tapeouts;
asap7 is predictive. Details, including the tools inside the image:
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
