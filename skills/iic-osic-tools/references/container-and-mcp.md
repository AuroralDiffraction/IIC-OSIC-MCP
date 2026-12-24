# Container, MCP server, install and data transfer

## Why an MCP server
The agent's other routes into the container fail:
- A cloud workspace or the desktop app's sandboxed shell (`device_bash`) runs in an isolated VM that
  cannot see Docker on the host.
- Computer use treats terminal apps as click-only.
- The noVNC page (http://localhost, port 80) asks for the VNC password, which the agent must not type
  (the image default is `abc123`; the user may type it themselves).

`server/iic_osic_mcp.py` (stdio, Python standard library only) runs on the host and only ever calls
`docker ps`, `docker inspect` and `docker exec` into the one IIC-OSIC-TOOLS container.
The other files of `server/` must sit next to it: `eda_helper.py` and the `eda_*.py` modules (the
container half of the native EDA tools) and `tool_catalog.json` (read by `tool_guide`). The server
copies the Python files into the container (`/tmp/iic_mcp/eda_<hash>/`, once per container and
version) and runs them there with the container's Python.

## Install
One line, from the repository (`install/` folder), with defaults: pulls the image, starts the
container, installs the MCP server for the Claude clients it finds and installs the skills.

```bash
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash
# step by step, asking at each stage
curl -fsSL https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.sh | bash -s -- --interactive
```
```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1 | iex
# step by step
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/AuroralDiffraction/IIC-OSIC-MCP/main/install/install.ps1))) -Interactive
```
From a clone: `python install/setup.py` (same options: `--interactive`, `--dry-run`, `--no-container`,
`--no-mcp`, `--no-skills`, `--client desktop|code|all`, `--pdk sky130A`, `--tag 2026.11`, …;
`--help` lists them). Claude Code users can instead add the repo as a plugin marketplace
(`/plugin marketplace add AuroralDiffraction/IIC-OSIC-MCP`, then
`/plugin install iic-osic-mcp@iic-osic-mcp`), which brings the MCP server and the skills.

Manual Claude Desktop config (Settings → Developer → Edit Config), next to existing servers:
```json
"iic-osic-tools": {
  "command": "python",
  "args": ["C:/Users/<you>/.iic-osic-mcp/server/iic_osic_mcp.py"],
  "env": {"IIC_PDK": "sky130A"}
}
```
On Windows `python` may be the Microsoft Store stub; use the full path from `where python`. Fully quit
Claude (tray → Quit) after editing, start the container, reopen Claude. Claude Code:
`claude mcp add --scope user iic-osic-tools -- python3 /path/to/server/iic_osic_mcp.py`.

Other MCP clients (Cursor, Windsurf, Gemini CLI, Cline: `mcpServers` JSON; VS Code: `servers` with
`"type": "stdio"`; OpenAI Codex: `[mcp_servers.iic-osic-tools]` in `~/.codex/config.toml`): run
`python install/setup.py --print-config` for entries with the real paths, see the repository README.

`python server/iic_osic_mcp.py --check` prints what `environment` would return: a quick test outside Claude.

### Server environment variables
| variable | default | meaning |
|---|---|---|
| `IIC_CONTAINER` | auto | container name; auto = the single running container whose name or image contains `IIC_MATCH` |
| `IIC_MATCH` | `iic-osic-tools` | substring for auto-detection |
| `IIC_DOCKER` | `docker` | docker or podman executable (full path if not on PATH) |
| `IIC_PDK` | container default | PDK selected for calls that don't pass `pdk=` |
| `IIC_WORKDIR` | `/foss/designs` | default working directory, base for relative paths and `.mcp_jobs/` |
| `IIC_DISPLAY` | `:1` | X display inside the container |
| `IIC_XVFB` | `1` | start a headless Xvfb on `IIC_DISPLAY` when no X server is there |
| `IIC_XVFB_SIZE` | `2552x1308x24` | Xvfb screen size |
| `IIC_SIM_SLOTS` | cores − 2 | simulations at once (read when the manager starts) |
| `IIC_SIM_DIR` | `/foss/designs/.mcp_sims` | results of `sim_*` and `study_*`; agents with the same folder share a manager |
| `IIC_WAIT_S` | by client | longest `sim_wait` per call: 3000 s for Claude Code, 50 s for others |
| `IIC_AGENT` | client name and process | owner name shown to other agents |
| `IIC_QUIET` | `1` | sets `IIC_OSIC_TOOLS_QUIET=1`, removing the `[INFO] Final PATH…` banner from every result |

## Tool behaviour
| tool | does | notes |
|---|---|---|
| `environment` | `docker inspect` + one exec | version, PDKs, tools, display |
| `run_command` | `docker exec … bash -lc '<pdk switch>; <command>'` | relay limit ~140 s in remote sessions whatever `timeout_s` says; output clipped at 30 kB (head + tail kept) |
| `start_job` | writes `run.sh` + `cmd.sh` to `.mcp_jobs/<name>/`, runs `setsid bash run.sh` detached | `pid`, `rc`, `log.txt`; refuses to start over a running job of the same name; exit code 97 = PDK switch failed, 98 = bad workdir |
| `job_status` | reads those files | `died` = no `rc` and the pid is gone |
| `stop_job` | `kill -TERM -<pgid>`, then `-KILL` | writes `rc=143` |
| `write_file` | `cat > path` via stdin | creates parents; `append=true` uses `>>` |
| `read_file` | `tail -n +start | head -n max` | binary files refused |
| `view_image` | reads the file with Python/Pillow in the container | converts and downscales to stay under ~4.5 MB |
| `launch_gui` | `docker exec -d` | ensures an X server on `IIC_DISPLAY` |
| `screenshot` | ImageMagick `import`, else `xwd`+`convert`, else Pillow `ImageGrab` | the 2026.11 image has Pillow, not ImageMagick |
| `tool_guide` | reads `tool_catalog.json` on the host | works without a running container |
| native tools (`pdk_info` … `coverage_report`) | `docker exec … bash -lc '<pdk switch>; exec python3 /tmp/iic_mcp/eda_<hash>/eda_helper.py <tool> <base64 JSON>'` | the helper prints one `@@IIC_RESULT@@{json}` line (text, images, is_error); `background=true` runs the same command through `start_job` with `--text`; `librelane_run` is a `start_job` of `librelane --manual-pdk …`. Reference: `native-tools.md` |
| `sim_*`, `study_*` | `docker exec … eda_simd.py`, which talks to the manager over a socket in `/tmp/iic_sim_<uid>_<hash>/` | the first call starts the manager; if it cannot start, runs are launched directly. One detached runner process per simulation, so results survive a crash of the manager. Results: `.mcp_sims/`. `sim_wait` sends progress notifications and can be cancelled |

PDK switching: the container's `sak-pdk` is an alias for `source sak-pdk-script.sh`. That script's
exit status is meaningless (its last line is `[ -n "$GF_PDK_OPTION" ] && echo …`), so the server checks
`$PDK` afterwards instead. If you switch by hand in a command, do the same:
`source sak-pdk-script.sh sky130A >/dev/null; [ "$PDK" = sky130A ] || exit 1`.

## Container facts (IIC-OSIC-TOOLS 2026.11)
Ubuntu 24.04 base, user uid 1000 (`whoami` may fail, harmless), home `/headless`, designs in
`/foss/designs` (host: `~/eda/designs` or `%USERPROFILE%\eda\designs`), PDKs in `/foss/pdks`, tools
in `/foss/tools`. Default PDK `ihp-sg13g2` unless the container was started with `-e PDK=…` or
`$DESIGNS/.designinit` sets one. Start scripts and container names:
`start_vnc.sh` → `iic-osic-tools_xvnc_uid_<uid>`, the Windows `.bat` scripts and older versions →
`iic-osic-tools_xvnc` / `iic-osic-tools_xserver`. This repo's installer uses the same names as the
upstream VNC scripts, so either can manage the container afterwards.

## Display modes: VNC vs X forwarding
VNC mode (`start_vnc`): an X server on `:1`, noVNC on port 80, VNC on 5901. X-forwarding/WSLg mode
(`start_x`): `DISPLAY=:0` points at the user's own desktop and `:1` does not exist. The server starts
a private `Xvfb :1` before `launch_gui`/`screenshot` when needed (`IIC_XVFB=0` disables it). Never
use `DISPLAY=:0` yourself: windows would pop up on the user's screen. A window needs 1–2 s to map;
a screenshot right after `launch_gui` can be black.

GUI notes: xschem has no `--geometry` flag (use `set initial_geometry {2540x1260+0+0}` in an
xschemrc); headless xschem `--svg`/`--png` exports are unreliable, so show the GUI and take a
screenshot. KLayout opens a first-run tip dialog nobody can dismiss: for images prefer batch
rendering (`klayout -z -r render.py`) and `view_image`. Close what you start:
```bash
for p in $(pgrep -x klayout); do tr '\0' ' ' </proc/$p/cmdline | grep -q -- 'top.gds' && kill $p; done
```

## Moving files
- **Into the container:** `write_file` (text). For many files from a clone, the installer's
  `--deploy-kits` (or `docker cp` on the host) is faster. Binary inputs: generate them in the container.
- **To the user:** they are already in the designs folder on the host; give the path.
- **To you:** text via `read_file`; images via `view_image`. Other binaries or bulk data, if folder
  access to the host's designs folder is not granted, through the screenshot channel:
  ```text
  run_command: cd <dir> && gzip -9 -c bundle.json > bundle.json.gz && md5sum bundle.json.gz
  launch_gui:  python3 <kit>/show_data.py <dir>/bundle.json.gz 15     (analog kit script)
  screenshot   (note the saved PNG path in the result)
  your side:   python3 scripts/decode_screenshot.py <png> bundle.json.gz <md5>
  ```
  About 4.7 MB per screen; always compare the md5. Never hand-transcribe base64.

## Host notes
Projects with simulations and LibreLane runs grow quickly (tens to hundreds of MB, mostly `runs/`,
`.raw` files and RC netlists). Mention it before long sweeps if the host disk is nearly full.
