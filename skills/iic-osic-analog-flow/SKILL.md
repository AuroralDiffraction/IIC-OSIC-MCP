---
name: iic-osic-analog-flow
description: "Example analog flow for the iic-osic-tools MCP server, reusable as a template. Takes op amps and OTAs in the sky130A open PDK inside IIC-OSIC-TOOLS from specs to signed-off layout with debugged kit scripts. Covers gm/Id sizing, single-ended and fully differential OTAs (folded and telescopic cascode, CMFB design and Middlebrook loop gain), ngspice characterization (AC, CMRR/PSRR, noise, transient, 45 PVT corners, Monte Carlo), generated xschem schematics, scripted magic layout with a maze router, DRC, netgen LVS, RC extraction, post-layout simulation and IEEE-style reports. Includes the telescopic-cascode fully differential OTA reference workflow. Use it whenever the user asks to design, size, simulate, lay out or verify an op amp, OTA, amplifier, CMFB or bias circuit with open-source tools, or wants a worked example of a full analog flow. Load the iic-osic-tools skill too, for the connection, PDK selection and generic flows."
---

# Example analog flow: OTAs in sky130A via the IIC-OSIC-TOOLS MCP server

This skill is the worked analog example for the generic **iic-osic-tools** MCP server and skill. It
captures a complete, proven flow used end to end on two sky130A designs: a fully differential
telescopic-cascode OTA with CMFB (`examples/tele_ota/`, the reference workflow walked through in the
repository's `docs/examples/telescopic-ota/`) and a single-ended folded-cascode op amp
(`examples/fc_opamp/`). Both went from device characterization to RC-extracted post-layout
verification and a two-column IEEE report, all run inside the user's Docker container. Reuse the
scripts rather than rewriting them. Each was debugged against real tool behaviour, and the pitfalls
below each cost an iteration to find. For another PDK, keep the structure and replace the device
names, model includes and layout generator calls (`iic-osic-tools` → `references/pdks.md`).

## 0. Check the connection first

Connection, tools, PDK switching and container facts are in the **iic-osic-tools** skill (load it).
Its tools appear as `mcp__remote-devices__iic-osic-tools__*` in linked cloud sessions (load them with
one ToolSearch `select:` call). Start with `environment`, then confirm this flow's tools:
`run_command` with `source /foss/designs/<proj>/env.sh; which xschem ngspice magic netgen; ls /foss/designs`.
If the tools are missing, see that skill's `references/container-and-mcp.md` (one-line installer).

**Server 3.0 native tools** do several steps below without the kit's scripts: `xschem_netlist`
(add `lvs=true` for the LVS netlist), `ngspice_run` (prints every `.meas`, writes one raw file with
all plots), `plot_waveforms`, `magic_drc`, `klayout_drc`, `magic_extract` (`lvs`/`pex`/`rcx`),
`netgen_lvs`, `parasitic_report` (outp/outn symmetry), `layout_render`. Use them for checks and
quick looks; keep the kit scripts for what they automate (sizing, layout generation, suites). Before
and after drawing layout, read the **iic-osic-tools** skill's `references/analog-layout-guide.md`
(matching, dummies, LDE, routing symmetry, guard rings, EM/IR, antenna) and judge the result with
its §9 checklist.

Container facts that matter here: designs in `/foss/designs` (the host's `eda/designs` folder,
persistent), default PDK **ihp-sg13g2**, so always `source $PROJ/env.sh` (it sets sky130A) or pass
`pdk="sky130A"`. With MCP server 2.0, `start_job`/`job_status` can replace `launch_gui` +
`run_job.sh` below (same idea: detached, logged, `DONE rc=N`); the kit's `run_job.sh` keeps working.

**After a pause** (the user's PC slept, the chat resumed days later), detached jobs were killed with
the session. Before using any result, check that it finished: the log ends with `DONE rc=0` and
`metrics.json` has every expected key (`corners`, `mc`). A missing `mc` key meant the Monte Carlo
never completed.

## 1. Ground rules (why they matter)

1. **The relay times out after about 140 s.** Anything longer (sweeps, corners, Monte Carlo,
   RC-extracted runs) goes through `launch_gui` + `scripts/run_job.sh <name> <cmd…>`, which
   detaches and logs to `$PROJ/logs/<name>.log`. Then poll with
   `for i in $(seq 1 24); do grep -q DONE log && break; sleep 5; done`. A timed-out call may still
   be running, so check `pgrep -af` before re-launching. Two suites can run at once (28 cores);
   the Monte Carlo slows to about a third while an RC suite runs beside it.
2. **`launch_gui` expands `$VARS` in the outer login shell before anything you source runs.**
   `launch_gui 'bash -c "source env.sh; cd $PROJ/pex ..."'` ran with an empty `$PROJ` and silently did
   nothing. Put multi-step commands in a script (`run_pex.sh`, `layout_flow.sh`) and launch that
   through `run_job.sh`.
3. **Output is clipped to 30 kB**, and every call prints two `[INFO] Final PATH…` lines. Ignore them,
   and print summaries rather than raw data.
4. **Never `pkill -f <pattern>` when the pattern also appears in your own command line**: it kills
   the shell running the command (exit 143). Kill by process name and cmdline instead:
   `for p in $(pgrep -x xschem); do tr '\0' ' ' </proc/$p/cmdline | grep -q rcfile && kill $p; done`.
5. **You can't click or type in the VNC desktop** (no xdotool). Use the GUI only to *show* results
   with `launch_gui` + `screenshot`, and close what you open. Dialogs you can't dismiss
   (for example KLayout's first-run tip) are another reason to kill the process when done.
6. **Getting files out of the container.** Folder access from Claude's workspace may be denied.
   The reliable channel is the screenshot tool, which saves a lossless full-resolution PNG on Claude's
   side (its path is printed in the tool result):
   - **Data:** `gzip` (or `tar czf` several files) → `launch_gui "python3 $PROJ/scripts/show_data.py <file.gz> 15"` →
     `screenshot` → (on Claude's side) `python3 <iic-osic-tools skill>/scripts/decode_screenshot.py <png> <out> <md5>`.
     Always compare the md5. Capacity is several MB per screen.
   - **Images:** with MCP server 2.0, `view_image <png>` returns the file directly. Older servers:
     `launch_gui "python3 $PROJ/scripts/show_image.py <png> 12"` → `sleep 2` → `screenshot` → crop the
     white margins (a screenshot taken immediately came back black).
   - **Small text:** just `cat` it.
7. **No LaTeX in the container.** Build reports on Claude's side (§3.10).
8. **Writing into the container.** `write_file` creates text files (relative paths are under
   `/foss/designs`). Keep a local copy of every file you write, so you can diff, patch and package it
   later. For changes to long files, send a small patch script (exact-string replacements, each
   asserted to occur once) and apply it on both copies; compare `md5sum` on both sides. Re-sending a
   20 kB file for a five-line change wastes the context window.

## 2. Bootstrap a project

Reuse a kit. A kit mirrors a project tree: `env.sh`, `scripts/`, `layout/*.tcl`, `xschem/xschemrc`.
- `scripts/kit/`: single-ended op amp (`.subckt <cell> vdd vss inp inn out ibias`), folded cascode.
- `scripts/kit_fd/`: **overlay** for fully differential OTAs (`.subckt <cell> vdd vss inp inn outp
  outn vocm ibias`), telescopic cascode with CMFB. Copy `kit/` first, then `kit_fd/` on top.

Pick the source in this order:
1. **A reference project exists in the container** (`/foss/designs/sky130_fc_opamp` single-ended,
   `/foss/designs/sky130_tele_ota` fully differential):
   `bash <ref>/scripts/new_project.sh <ref> /foss/designs/<proj> <cell>`.
2. **A deployed kit** (`/foss/designs/_iic_flow_kit` or `_iic_flow_kit_fd`, placed there by the
   repo's installer with `--deploy-kits`, or `install/deploy_kit.py`): same command with the kit as source.
3. **Neither:** write every file of `scripts/kit/` (then `scripts/kit_fd/` for FD) into
   `/foss/designs/_iic_flow_kit[_fd]/` with `write_file`, then run `new_project.sh` from there.

`new_project.sh` rewrites the template paths and cell names (`sky130_fc_opamp`/`fc_opamp` and
`sky130_tele_ota`/`tele_ota`) to the new project. Then `source <proj>/env.sh`, which sets
`PROJ PDK=sky130A PDKPATH SPICE_USERINIT_DIR MAGICRC NETGEN_SETUP SKY130_LIB`.
`scripts/` contents, with what to adapt:

| script | role | adapt? |
|---|---|---|
| `char.py` | gm/Id, Vth, gm/gds, fT curves for nfet/pfet_01v8 vs L | no |
| `gmid_lookup.py` | gm/Id lookup on char.py data: `table`, `size <n\|p> <L> <gm/Id> <Id_uA>` → W, gm, ro, fT, VGS | no |
| `new_project.sh` | copies a kit or project into a new project, rewrites paths and the cell name | no |
| `design.py` | `TOPO` (device → type, D, G, S, B), `LVT` set + `model()`, `BASE`/`FINAL` sizing (`final_sizing.json` overrides), `GROUPS`, subckt writer, `tb_op`/`tb_ac` (FD: `tb_cmloop`, `corners`) | **yes: the circuit lives here** |
| `optimize.py` | `sens` (one L group at a time, W∝L) and `comb` (grid; FD version checks 3 corners + CM PM) | the grids only |
| `tune_mb5.py` / `tune_bias.py`, `tune_vbnc.py`, `variants.py` | bias-diode and variant sweeps over 5–7 corners | the swept values |
| `make_xschem.py` | writes `.sch`, `.sym` and testbench from `design.py` (label-connected) | the `PLACE` dict (**every** device) |
| `sims.py` | full characterization on any netlist with the kit's pinout | for other pinouts |
| `build_layout.py` | gencell devices → row placement → straps → maze router → `.mag` | `CORE_ROWS`/`BIAS_ROWS`, I/O |
| `layout_flow.sh`, `run_pex.sh` (FD kit) | build → DRC → LVS → GDS → PEX in one detached job | no |
| `diag_ir.py`, `diag_rpwr.py`, `diag_post.py` | post-layout debugging: supply IR drops, shorting supply R (VDD and VSS separately in FD), OP comparison | no |
| `export_bundle.py`, `report_data.py`, `render_layout.py` | report data bundle, OP/CM-loop data, KLayout PNG | lightly |
| `show_data.py`, `show_image.py` | screenshot transfer channel | no |
| `run_job.sh` | detached long jobs with logs | no |

## 3. Workflow

Use a task list. Run `source <proj>/env.sh; cd $PROJ/scripts` first; the commands below assume it.
The stages and the commands that worked:

**3.1 Specs and topology.** Fix VDD, CL, reference current and targets (A0, GBW, PM, SR, power)
up front and tell the user. In sky130 at 1.8 V the regular-Vt PMOS has |Vth| ≈ 1.0 V, which
dominates topology choice. Ask the user about topology, single-ended vs fully differential, scope and
report format when they are genuinely open (one `AskUserQuestion` with up to four questions). Background:
`references/sky130-notes.md`; FD specifics (CMFB, Vocm, headroom budget): `references/fully-differential.md`.

**3.2 Characterize devices and size with gm/Id.** `python3 char.py` (about 10 s) sweeps
nfet/pfet_01v8 at L = 0.15–4 µm. Then size each device from currents and roles instead of square-law
formulas:
```bash
python3 gmid_lookup.py table            # Jd, gm/gds, fT, VGS vs gm/Id (6–20) and L
python3 gmid_lookup.py size n 1 16.8 38.5   # -> W, gm, ro, fT, VGS for one device
```
Typical choices: input pair gm/Id 14–18, current sources 8–12 at long L, cascodes 11–14, a tail that
must sit low (telescopic) at gm/Id ≈ 16. PMOS gm/Id tops out near 16. Treat the result as a first
cut, usually within 20 % of the final W. The table's gm/gds assumes |VDS| = 0.6 V, and a device
sitting 0.15 V above Vdsat gets much less (281 → 110 for M3 in the reference). Method, worked
example and limits: `references/gmid-design.md`.

**3.3 Size and bias in `design.py`.** Iterate quickly with `python3 design.py op` (an operating-point
table with Vds−Vdsat margins and gm/gds) and `python3 design.py ac` (A0, GBW, PM); FD adds
`python3 design.py cm` (CMFB loop gain by double injection) and `corners` (7 corners, worst margins).
Keep every signal-path device at ≥ 0.1 V above Vdsat. Tune cascode-bias diodes with a corner sweep
(`tune_mb5.py`, `tune_bias.py`, `tune_vbnc.py`), never at tt alone: a single strongly inverted
Vcasn diode looked fine at tt and squeezed the cascode to 0.1 V at ss/125 °C/1.62 V. Two stacked
moderate-inversion diodes tracked the cascode VGS and raised worst-corner A0 by 1.8 dB.

**3.4 Optimize gain.** `python3 optimize.py sens` (fast), then `comb` **via run_job.sh**. Pick the
knee of gain vs ΣWL (or tt gain vs worst-corner gain) under the PM, GBW and, for FD, CMFB-PM limits.
Then set finger counts so mirrors use identical unit fingers, and re-check the bias margins across
corners. If worst-corner gain hardly moves with L, it is headroom-limited: fix the bias, not the
lengths. A few hand-picked variants (`variants.py`, e.g. more tail current for GBW margin, longer L
only on the fixed half of split loads) are cheaper than a bigger grid.

**3.5 Schematic.** `python3 make_xschem.py`, then netlist it:
```bash
cd $PROJ/xschem && xschem --rcfile xschemrc -q -x -n -s -o $PROJ/xschem/netlist <cell>.sch
sed -i 's/^\*\*\.subckt/.subckt/; s/^\*\*\.ends/.ends/' netlist/<cell>.spice   # top_subckt via --tcl doesn't stick
grep -c '^X' netlist/<cell>.spice                                              # must equal len(TOPO)
```
Then compare the xschem netlist with `design.subckt(FINAL)` device by device (nets, L, W, nf) and run
`tb_ac` on both; they matched exactly. A device missing from `PLACE` (MB8) was caught by the count.
The project `xschemrc` must *source* the PDK xschemrc; copying it breaks symbol paths. To show the
schematic: `launch_gui "cd $PROJ/xschem && xschem --rcfile xschemrc <cell>.sch"`. Window size
comes from `set initial_geometry {2540x1260+0+0}` in xschemrc; there is no command-line flag.

**3.6 Pre-layout characterization.**
`launch_gui "bash $PROJ/scripts/run_job.sh sims_pre python3 sims.py $PROJ/xschem/netlist/<cell>.spice $PROJ/sim/pre"`.
Single-ended (~2 min): AC, CMRR/PSRR, swing, buffer range, transients, noise, 45 PVT corners with
VCM = VDD − 0.7 V, 200-run Monte Carlo. Fully differential (~15 min, the Monte Carlo dominates):
servoed open-loop AC, CMFB closed-loop response and step, CM/supply rejection, output swing by
per-point AC, input CM range, unity-magnitude capacitive-loop transients, noise, 45 corners with
VOCM = VDD/2 + 0.1 V, and a Monte Carlo of offset, CMRR and PSRR (a symmetric schematic has no finite
dm CMRR without mismatch). Add `quick` to skip corners and Monte Carlo. Testbench details and ngspice
pitfalls: `references/simulation.md` and `references/fully-differential.md`.

**3.7 Layout.** `python3 build_layout.py gen` (PDK device generator, LVT included) then
`python3 build_layout.py build`. Then:
```bash
cd $PROJ/layout && magic -dnull -noconsole -rcfile $MAGICRC drc.tcl          # -> drc_report.txt, "DRC_TOTAL n"
magic -dnull -noconsole -rcfile $MAGICRC extract_lvs.tcl
cd $PROJ/lvs && netgen -batch lvs "<cell>_ext.spice <cell>" "<cell>_sch.spice <cell>" $NETGEN_SETUP lvs_report.txt > netgen.log
grep -E 'Final result|match' netgen.log | tail -3                             # want "Circuits match uniquely."
cd $PROJ/layout && magic -dnull -noconsole -rcfile $MAGICRC write_gds.tcl
```
The FD kit wraps all of this, plus PEX, in `layout_flow.sh` (run it through `run_job.sh`). The LVS
schematic netlist is written from `design.py` (`X… <model> L= W= nf= m=1`). Router design, DRC rule
numbers and the fixes that took DRC from 2784 errors to 0: `references/layout.md`.
**Route supplies first, on wide rails, with many parallel accesses.** Minimum-width supply trees gave
a −2.3 mV offset and cost 30 dB of CMRR (single-ended); in the FD OTA, IR drop under a wide,
high-gm/Id tail showed up as output-CM error (5.9 → 14.6 mV) until `MAX_SUPPLY_EXTRA` went from 2 to 6.

**3.8 Parasitic extraction and post-layout simulation.**
```bash
rm -f $PROJ/pex/<cell>_flat.*; cd $PROJ/pex && magic -dnull -noconsole -rcfile $MAGICRC $PROJ/layout/extract_pex.tcl
sed 's/<cell>_flat/<cell>/g' <cell>_rcx.spice > <cell>_rcx_sim.spice      # also _cx (C only); run_pex.sh does both
launch_gui: run_job.sh sims_post python3 sims.py $PROJ/pex/<cell>_rcx_sim.spice $PROJ/sim/post
```
RC netlists simulate 3–5× slower (the FD suite took about 40 min). First run a quick `t_ac` on the
schematic, C-only and RC netlists side by side. If offset, CMRR, PSRR or CM error differ between C-only
and RC, run `diag_rpwr.py` (shorts the supply R, VDD and VSS separately) and `diag_ir.py` (source IR
drop per finger) before guessing. Keep the first layout's extracted netlist (`pex/v1/`) for the
before/after comparison in the report.

**3.9 Inspect visually.** Render the GDS (`klayout -z -r render_layout.py`) and show it with
`view_image` (server 2.0; older servers: `show_image.py` + `screenshot`). Look at the layout once; it's the quickest sanity check.

**3.10 Report.** Bundle the data (`report_data.py`, `export_bundle.py` → `report/data/bundle.json`;
record design iterations and diagnostics from the logs as `iterations.json`/`diag.json` so the text
can cite them), transfer it (§1.6), then build on Claude's side with `assets/report_template/`
(single-ended) or `assets/report_template_fd/` (fully differential): `plots.py`, `main.tex`,
`schematic.tex`. See `references/report.md`: IEEEtran install (needs `apt-get update` first),
siunitx and tabular pitfalls, figure checks, and the script that cross-checks every number in the
text against the data. Run that check; it has caught wrong values both times.

**3.11 Deliver.** Results stay in `/foss/designs/<proj>` (the user's `eda\designs`). Send the PDF
and report source with SendUserFile, and write a `README.md` into the project with the rerun commands.
State open issues honestly (for example, GBW below target at hot corners, narrow input CM range, or
no common-centroid layout).

## 4. When something fails

Debug in this order, because each step is cheaper than the next:
1. Read the tool's own message and look it up in `references/troubleshooting.md`, which maps
   MCP, ngspice, xschem, magic, DRC, netgen and LaTeX messages to causes and fixes, including every
   one hit while building the references.
2. For circuit misbehaviour, run `python3 design.py op` before anything else. A dead input pair,
   devices in triode and wrong bias nodes are visible there immediately (A0 = −98 dB came from a tail
   gate on the wrong net). For FD, check the output CM and `vcmfb` too.
3. For post-layout surprises, compare the C-only and RC extractions, then run `diag_rpwr.py` /
   `diag_ir.py`. Map DRC coordinates to terminals with `layout/terms.json`.
4. For a measurement that looks wrong (20 mV of swing, 234 V/µs slew), plot or print the raw data
   before touching the circuit: both were testbench artefacts.
Fix the generator or script, not the output file, so the fix survives the next rebuild.

## 5. Reference results (sanity check)

Both: sky130A, 1.8 V, CL = 2 pF (per output for FD), Iref = 10 µA.
- **Folded cascode, single-ended** (`examples/fc_opamp/`, 20 devices, 73.8 × 63.6 µm). Schematic →
  RC: A0 76.1 → 76.1 dB, GBW 49.4 → 48.6 MHz, PM 72.8° → 71.6°, SR +34.9/−31.3 → +34.6/−30.4 V/µs,
  CMRR 100 → 86 dB, offset σ 2.38 → 2.25 mV, about 390 µW. 45 corners (RC): A0 70.2–78.0 dB,
  PM ≥ 69.9°, GBW 37.9–58.4 MHz.
- **Telescopic cascode, fully differential with CMFB** (`examples/tele_ota/`, 27 devices,
  82.5 × 80.9 µm, 342 µW). Schematic → RC: A0 82.8 → 82.9 dB, GBW 87.0 → 84.9 MHz, PM 80.7° → 80.2°;
  CMFB loop 73.8 dB / 7.8 MHz / 76.3°; slew 49 V/µs differential; 0.1 % settling 37 ns (unity-magnitude capacitive loop);
  9.2 nV/√Hz; swing ±0.40 V differential (−6 dB); input CM range 0.84–1.02 V. Schematic corners:
  A0 72.8–86.3 dB, GBW 69.6–102.7 MHz, PM ≥ 80.5°. RC: slew 47.9 V/µs, 45 corners A0 72.9–86.4 dB,
  GBW 68.1–100.1 MHz, PM ≥ 80.0°; Monte Carlo (200) offset σ 1.16 → 1.18 mV, CMRR median 76.3 → 75.4 dB,
  output-CM error σ 18.8 → 17.1 mV. Full table: `examples/tele_ota/PROJECT_README.md`.

If a new run of a reference design deviates strongly from these numbers, suspect the environment
(PDK version, a missing `.spiceinit`) before the circuit.

## Files in this skill

- `references/fully-differential.md`: CMFB design facts, Middlebrook loop gain, FD testbenches, telescopic headroom, bias tracking.
- `references/gmid-design.md`: the gm/Id sizing method, role-based choices, worked example, how far to trust the lookup.
- `references/troubleshooting.md`: error messages and symptoms → meaning → fix, for every tool in the flow.
- `references/sky130-notes.md`: PDK paths, model and corner usage, device facts (incl. LVT), gencell parameters.
- `references/simulation.md`: testbench recipes, metric definitions, ngspice pitfalls.
- `references/layout.md`: placement and routing method, DRC/LVS/PEX recipes, issues hit and fixes.
- `references/report.md`: IEEE report build, figure and number checks.
- `references/distribution.md`: repository layout, install scripts, packaging the skills.
- MCP server, install, container and data-transfer details: the **iic-osic-tools** skill
  (`references/container-and-mcp.md`, `scripts/decode_screenshot.py`).
- `scripts/kit/`: single-ended project kit to deploy into the container (see §2).
- `scripts/kit_fd/`: fully differential overlay (design, sims, schematic, layout, tuning, report, diagnostics).
- `assets/report_template/`, `assets/report_template_fd/`: IEEE report templates (`main.tex`, `schematic.tex` CircuiTikZ, `plots.py`).
- `examples/fc_opamp/`, `examples/tele_ota/`: reference schematics, symbols, testbenches and project READMEs.
