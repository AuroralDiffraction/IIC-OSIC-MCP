# Errors and symptoms: meaning and fix

Entries marked **(seen)** occurred while building the UART reference. The others are common messages
from the same tools.

## MCP / container
| message or symptom | meaning | fix |
|---|---|---|
| tool call returns after ~140 s with a timeout **(seen in the analog skill)** | relay limit; the command may still run | long work via `launch_gui` + `run_job.sh`; check `pgrep -af librelane` before relaunching |
| `exit code: 143` | your own `pkill -f` pattern matched your shell | kill by `pgrep -x` + cmdline check |
| `$'\r': command not found`, `bad interpreter` | CRLF from a Windows-written file | `sed -i 's/\r$//' file` |
| `launch_gui 'bash -c "cd $PROJ …"'` does nothing | `$PROJ` expanded empty in the outer shell | absolute paths, or a script run through `run_job.sh` |

## LibreLane
| message or symptom | meaning | fix |
|---|---|---|
| run uses IHP cells / `sg13g2` in logs | container default PDK | `--pdk sky130A --scl sky130_fd_sc_hd --manual-pdk --pdk-root /foss/pdks` |
| `DONE rc=2` but `final/` exists **(seen)** | a checker step failed (timing/slew/fanout/DRC/LVS) after streaming out | read `metrics.json` / `diag_timing.py`; the GDS is there |
| `494 Lint warnings found`, all `%Warning-TIMESCALEMOD` **(seen)** | `` `timescale `` in user RTL vs. cell blackboxes without one | remove the timescale from RTL |
| identical metrics after a config change **(seen)** | the change did not reach the step that matters (`PNR_CORNERS` vs resizer `STA_CORNERS`) | check `resolved.json` and the step log's `define_corners` line |
| `Unknown variable` / `deprecated` warnings | name changed between OpenLane 2 and LibreLane | grep the package (`librelane/config/flow.py`, `steps/*.py`) for the current name |
| global placement error about utilization/density, or divergence | core too small | lower `FP_CORE_UTIL` or raise `PL_TARGET_DENSITY_PCT` above utilization |
| `[ERROR DRT-…] … cannot route` / many route DRC errors | congestion | lower utilization/density, check pin placement, `GRT_ALLOW_CONGESTION` only for diagnosis |
| `Checker.MaxSlewViolations` failed, slews ~1.1–1.2 ns at ss **(seen)** | delay cells as fanout buffers | exclude `clkdlybuf4s*`, `dlygate*`, `dlymetal*` |
| `Checker.MaxSlewViolations` with 5–10 % overshoot at max_ss **(seen)** | estimate-vs-RCX gap | `PNR_CORNERS` max_ss, slew margins 35/40 %, exclude `buf_1`, `clkbuf_1`, `*_0` |
| fanout violations, nets with `ANTENNA__*` pins **(seen)** | heuristic diodes after repair | `RUN_HEURISTIC_DIODE_INSERTION: false` (if GRT antenna check is clean) |
| `clkbuf_leaf_*` fanout > limit **(seen)** | CTS clustering | `CTS_SINK_CLUSTERING_SIZE` ≤ `MAX_FANOUT_CONSTRAINT` |
| `[STA-1171] … default_fanout_load is 0.0` (sky130_ef_io libs) **(seen)** | harmless: IO libs loaded by default | ignore |
| `Using generic fallback SDC` **(seen)** | no `PNR_SDC_FILE` | fine for single-clock blocks; write an SDC for real I/O budgets |
| LVS `Netlists do not match` | usually a macro without a proper LEF/GDS/netlist, or power pin naming | check `*-netgen-lvs/*.log` for the first mismatching net; `VDD_NETS`/`GND_NETS` |
| `magic__drc_error__count` > 0 with only std cells | rare; overlapping manual objects, a PDN override | open `*-magic-drc/reports/*.rpt`, locate in KLayout |

## Simulation and lint
| message | meaning | fix |
|---|---|---|
| `warning: timescale for X inherited from another file` **(seen)** | RTL without timescale under a TB with one | intended; `-Wno-timescale` |
| `%Warning-UNUSEDSIGNAL` on padded vectors **(seen)** | Verilator `-Wall` | local `lint_off UNUSEDSIGNAL` around the declaration |
| GLS all X | flop without reset, or the powered netlist without supplies | add reset; use `final/nl/` |
| `Unknown module type: sky130_fd_sc_hd__…` | cell models not compiled in | add `primitives.v` and `sky130_fd_sc_hd.v` with `-DFUNCTIONAL -DUNIT_DELAY=#1` |
| `Unable to get version from ivlpp -V` **(seen)** | `iverilog -V` prints to stderr in a pipe | `iverilog -V 2>&1 \| grep Icarus` |

## KLayout / rendering
| symptom | fix |
|---|---|
| batch render (`klayout -z -r`) prints `registered KLayout library 'sg13g2…'` | harmless (IHP libs auto-registered) |
| render is mostly purple/pink at page size **(seen)** | dense met2/met3; add a 40 µm zoom panel (`render_layout.py` writes `_zoom.png`) |

## Report (LaTeX on Windows/TeX Live)
| message | meaning | fix |
|---|---|---|
| `Unicode character ^^G (U+0007)` **(seen)** | a heredoc turned `\a` into BEL while patching | patch with a script file using raw strings; check for control characters |
| `Overfull \hbox` in a table with long `\texttt` names **(seen)** | identifiers cannot break | `>{\raggedright\arraybackslash}p{…}` columns and `\_\allowbreak{}` |
| siunitx error on `\SI{$-1.2$}{…}` | math in siunitx numbers | plain numbers; minus as `$-$` in text tables |
