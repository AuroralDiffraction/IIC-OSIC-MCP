# iic-osic-mcp

An MCP server and agent skills that connect an AI assistant directly to the
[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) container, so it can run **agentic,
full-workflow analog, digital and mixed-signal IC design** on open-source tools with open PDKs:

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
   │  MCP: environment · run_command · start_job · job_status · stop_job
   │       write_file · read_file · view_image · launch_gui · screenshot
   ▼
server/iic_osic_mcp.py   stdio, Python standard library only; runs only docker ps / inspect / exec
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
| `--client desktop\|code\|all\|none` | clients the installer registers itself (Claude Desktop, Claude Code); `none` for other tools |
| `--no-container`, `--no-mcp`, `--no-skills` | skip a stage (e.g. you already run the container) |
| `--deploy-kits` | copy the analog example kits into the container |
| `--engine podman` | use Podman instead of Docker |
| `--print-config` | print ready-to-paste MCP entries for other AI tools, with your paths filled in |

Restart your AI tool afterwards so it starts the MCP server.

Requirements: Docker Desktop / Docker Engine or Podman, ~20 GB free disk for the image, Python 3.8+
on the host (no packages).

## Connecting other AI tools

The installer edits the configuration of Claude Desktop and Claude Code itself. Every other MCP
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
- Tools that load skills folders (Claude Code `~/.claude/skills/`, and others that support the format):
  the installer copies them for Claude Code; copy `skills/*` to your tool's skills folder otherwise.
- Apps that accept uploaded skills (e.g. claude.ai / Claude Desktop under Settings → Capabilities →
  Skills): upload `dist/iic-osic-tools.skill` and `dist/iic-osic-analog-flow.skill` (zip files made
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
- "Design a telescopic fully differential OTA in sky130A and take it to post-layout" (the worked
  example below).

Projects live in `/foss/designs/<project>` (your designs folder), each with a README of rerun commands.

## The MCP server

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
| [`iic-osic-tools`](skills/iic-osic-tools/SKILL.md) | generic: using the MCP tools, PDK selection and per-PDK model includes (tested on 2026.11), analog and digital flow recipes, LibreLane, mixed-signal integration, troubleshooting |
| [`iic-osic-analog-flow`](skills/iic-osic-analog-flow/SKILL.md) | **example flow**: op amps and OTAs in sky130A from gm/Id sizing to RC-extracted verification and an IEEE report, with debugged kit scripts (design, simulation suite, schematic generator, layout generator with router, diagnostics, report templates) |

## Example analog workflows

The analog skill and its report tooling are included as worked examples. Both designs were taken
from gm/Id sizing to RC-extracted post-layout verification and an IEEE-style report written by the
AI agent.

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
install/                       install.sh, install.ps1 (one-line), setup.py (quick / --interactive /
                               --print-config), package_skill.py, deploy_kit.py
skills/iic-osic-tools/         generic skill (+ references: container, PDKs, analog, digital, troubleshooting)
skills/iic-osic-analog-flow/   example analog flow (kits, report templates, reference designs)
docs/examples/                 telescopic-ota/ and folded-cascode-opamp/: walkthroughs and reports
.claude-plugin/, .mcp.json     Claude Code plugin + marketplace manifests
```

## Licensing
This repository is MIT-licensed (`LICENSE`). IIC-OSIC-TOOLS is Apache-2.0 (JKU Linz). It isn't
redistributed here: the installers pull the published image and can run the official installer.
sky130, gf180mcu and the IHP PDKs are Apache-2.0; ics55 is limited to education/research tapeouts;
asap7 is predictive. Details, including the tools inside the image:
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
