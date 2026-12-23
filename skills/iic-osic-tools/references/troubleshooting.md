# MCP, container and flow-level errors

Entries marked **(seen)** occurred in real sessions. Tool-specific errors are in the example skills'
`references/troubleshooting.md`: iic-osic-analog-flow (ngspice, xschem, magic, netgen, LaTeX) and
iic-osic-digital-flow (LibreLane, Yosys, OpenROAD, Icarus, Verilator, timing closure).

## MCP / container
| message or symptom | meaning | fix |
|---|---|---|
| MCP tools absent | server not installed, not started, or the client was not restarted | run the installer (or `python server/iic_osic_mcp.py --check`); fully quit and reopen Claude; check the config JSON is valid and `command` is a real Python (not the Windows Store stub) |
| `No running IIC-OSIC-TOOLS container found` | `docker ps` shows no matching container | ask the user to start it (re-run the installer, `start_vnc.sh`/`.bat`, `docker start <name>`), or set `IIC_CONTAINER` |
| `Several matching containers are running` | two containers match | set `IIC_CONTAINER`, or stop one |
| `Could not run 'docker'` | Docker not running or not on the PATH Claude starts with | start Docker Desktop; set `IIC_DOCKER` to the full path |
| `docker ps failed … permission denied … docker.sock` | Linux user not in the `docker` group | `sudo usermod -aG docker $USER`, log out and in |
| `Device '<pc>' did not respond within 140s` **(seen)** | relay timeout; the command may still be running | don't re-run blindly: `pgrep -af '[n]gspice'`, check logs; use `start_job` |
| `exit code: 143` **(seen)** | SIGTERM, typically your own `pkill -f` matching your command line | kill by `pgrep -x <name>` + cmdline check |
| `exit code: 124` **(seen)** | your `timeout N` killed it (e.g. xschem waiting for a window) | `-x` for batch xschem; `launch_gui` for GUIs |
| `exit code: 97` / job `done rc=97` | the requested PDK is not installed | `environment` lists installed PDKs; check spelling (`gf180mcuD`, `ihp-sg13g2`) |
| job `died` **(seen, as a missing DONE)** | container restarted, host slept, or it was killed | re-run with `start_job`; never use partial results |
| `Job '<n>' is still running` | name collision | `job_status`, `stop_job`, or another name |
| `Screenshot failed … X connection failed` **(seen)** | no X server on the display (X-forwarding mode) | server ≥ 1.1 starts Xvfb itself; else `launch_gui "Xvfb :1 -screen 0 2552x1308x24 -nolisten tcp"` |
| black screenshot right after `launch_gui` **(seen)** | window not mapped yet | wait 1–2 s, screenshot again |
| GUI window appears on the user's own desktop | `DISPLAY=:0` used in X-forwarding mode | use the server's display (`:1`); close the window |
| noVNC asks for a password **(seen)** | VNC auth | never type it; work through the MCP |
| two `[INFO] Final PATH…` lines in every result **(seen)** | login-shell banner | server 2.0 sets `IIC_OSIC_TOOLS_QUIET=1`; with older servers ignore or `grep -v INFO` |
| container name changed (`…_xvnc` → `…_xserver`) **(seen)** | another start script | harmless: auto-detection matches any name containing `iic-osic-tools` |
| `$VAR` empty inside a `launch_gui 'bash -c "…$PROJ…"'` **(seen)** | the outer login shell expanded it first | use `start_job` (command stored verbatim) or a script file |
| folder access to the host's designs folder denied **(seen)** | client policy | use `read_file`/`view_image`, or the screenshot data channel |

## PDK and environment
| symptom | meaning | fix |
|---|---|---|
| ngspice `could not find a valid modelname` / `unknown subckt` | wrong or default PDK, or model section not loaded | `echo $PDK` in the same call; use the includes in `pdks.md` |
| IHP: `.lib cornerMOSlv.lib` not found, or PSP device unknown | `SPICE_USERINIT_DIR` not pointing at the IHP ngspice folder (sourcepath and OSDI come from its `.spiceinit`) | select the PDK with `pdk=`/sak-pdk instead of setting `PDK` alone |
| `source sak-pdk-script.sh X` returns 1 but `$PDK` is right **(seen)** | the script's last line is a false `[ -n "$GF_PDK_OPTION" ]` test | check `$PDK`, not the exit status |
| xschem symbols missing (`not found` boxes) | project xschemrc copies instead of sourcing the PDK xschemrc, or wrong PDK | `source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc` in the project xschemrc |
| KLayout warns about `GF_PDK_OPTION` | gf180 without the switch | select gf180mcuD with `pdk=` (sets it to D) |
| several ngspice runs at once are slower than expected **(seen)** | the image's `spinit` sets `num_threads=8`, so every process starts 8 threads (`OMP_NUM_THREADS` does not change it) | make a folder with a `.spiceinit` holding `source <the PDK's .spiceinit>` (if `$SPICE_USERINIT_DIR` has one) and `set num_threads=1`, and run with `SPICE_USERINIT_DIR=<that folder>`; `sim_submit` does this for you |
| parallel sky130 runs get killed or the PC swaps | each ngspice with the full sky130 models took about 380 MB (IHP: 20 MB) | limit the number of runs by memory as well as by cores; `sim_submit` does |
| `.meas` of the AC analysis missing although the AC ran **(seen)** | ngspice evaluates `.meas` only for the last analysis of a deck | `ngspice_run` / `sim_submit` (server ≥ 3.2), or one `.control` block with a `meas` after each analysis |
| IHP KLayout LVS: circuit missing, or "match" on nothing **(seen)** | devices written as `X` calls (simulation netlist) are dropped by the deck | `xschem_netlist(lvs=true)`; `klayout_lvs` converts MOS, C, R and diodes itself |
| `FasterCap` (or another tool) not found from `docker exec … bash -c` **(seen)** | tool paths are set in the login shell | `bash -lc`, or the MCP tools |
| the rest of a shell loop or here-document is skipped after `sta`/`openroad` **(seen)** | they read standard input | add `</dev/null` |
| own Python packages vanish after setting `PYTHONPATH` **(seen)** | the image uses `PYTHONPATH` for its tools | extend it: `PYTHONPATH=mydir:$PYTHONPATH` |
| `$DESIGNS/.designinit` silently changes the PDK | user config sourced at login | read it (`environment` reports it); pass `pdk=` explicitly |

## Digital flow
| symptom | meaning | fix |
|---|---|---|
| LibreLane tries to download a PDK / ciel errors | `--manual-pdk` missing | `librelane --manual-pdk --pdk "$PDK" --pdk-root "$PDK_ROOT" config.json` |
| `timing__setup__ws` negative | clock period not met | relax `CLOCK_PERIOD`, pipeline, `--flow optimizing` |
| placement fails, utilization too high | core too small | lower `FP_CORE_UTIL` / `PL_TARGET_DENSITY_PCT` or set `DIE_AREA` |
| routing DRC errors remain | congestion | lower density, more area, fewer pins on one side |
| LVS mismatch after macro integration | power pins or blackbox ports differ | check `USE_POWER_PINS` in the blackbox and `PDN_MACRO_CONNECTIONS` |
| Verilator lint errors stop the flow | lint is part of LibreLane's first steps | fix the RTL, or relax with the documented `LINTER_*` variables for known-benign warnings |
