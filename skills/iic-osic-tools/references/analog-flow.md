# Generic analog / custom flow

Commands for each step, independent of the circuit. For a complete, debugged implementation of every
step (sizing scripts, characterization suite, layout generator with maze router, report templates)
use the **iic-osic-analog-flow** skill; its kit is sky130A-specific but the structure carries over.

## Project skeleton
```bash
P=/foss/designs/<proj>; mkdir -p $P/{xschem,sim,layout,lvs,pex,scripts,logs}
cat > $P/env.sh <<EOF
export PROJ=$P
source sak-pdk-script.sh <pdk> >/dev/null; [ "\$PDK" = <pdk> ] || echo "PDK switch failed" >&2
export MAGICRC=\$PDKPATH/libs.tech/magic/\$PDK.magicrc
export NETGEN_SETUP=\$PDKPATH/libs.tech/netgen/\${PDK}_setup.tcl
EOF
printf 'source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc\nappend XSCHEM_LIBRARY_PATH :$env(PROJ)/xschem\n' > $P/xschem/xschemrc
```
Start every command with `source /foss/designs/<proj>/env.sh;` (or pass `pdk=`).

## 1. Device characterization (gm/Id)
`gmid_lookup` does this for sky130A, gf180mcuD and the IHP PDKs: tables per L, or W and fingers for a
wanted gm or current, simulated with the PDK models and cached. `op_report` then prints the same
quantities for every transistor of the real circuit. By hand, for other devices:
Sweep VGS at fixed VDS for a few L values with `.dc` + `.save @m.xm.<model>[gm]` etc. and tabulate
gm/Id, Id/W, gm/gds, fT vs L. Do it once per PDK and device flavour; keep the table in the project.
Operating-point parameter names depend on the model and the wrapper. For sky130 they look like
`@m.xm1.msky130_fd_pr__nfet_01v8[gm]`; for OSDI models (IHP PSP, asap7 BSIM-CMG) they differ. Run
`show` (or `display` / `listing`) on a one-device testbench first and copy the exact names.
The `pygmid` Python package is installed for gm/Id lookup tables; `$PDK_ROOT/asap7/libs.tech/pygmid/techsweep_asap7.py`
is an example of a sweep script that builds them.

## 2. Schematic and netlist
```bash
cd $PROJ/xschem && xschem --rcfile xschemrc -q -x -n -s -o $PROJ/xschem/netlist <cell>.sch
```
`-q` quit, `-x` no X, `-n` netlist, `-s` SPICE. For a subcircuit netlist of the top cell, the
`**.subckt` comment lines may need uncommenting: `sed -i 's/^\*\*\.subckt/.subckt/; s/^\*\*\.ends/.ends/'`.
Writing `.sch` files programmatically (label-connected, from a Python device table) is robust and
diffable; always count the `X` lines in the netlist against the intended device list.

## 3. Simulation
```bash
ngspice -b tb.spice -o tb.log                  # batch; use .control … .endc with wrdata/meas for numbers
Xyce tb.cir                                    # Xyce: SPICE dialect differences (no .control)
```
- Models: the per-PDK includes in `pdks.md`; `SPICE_USERINIT_DIR` must point at the PDK's ngspice
  folder (the PDK switch sets it), or OSDI models (IHP, asap7) are not loaded.
- Corners: switch the `.lib` section (tt/ss/ff/sf/fs or mos_tt…), temperature (`.temp`) and supply.
  45 combinations (5 process × 3 V × 3 T) run in a few minutes for an OTA: use `sim_submit` with `corners`.
- Monte Carlo: sky130 and gf180 have mismatch/statistical sections; IHP has `*_mismatch.lib` /
  `*_stat.lib` files. Loop in a `.control` block with `reset`/`alter` or run N netlists in parallel.
- Measure with `measure_waveform` (gain, GBW, phase margin, settling, noise, THD), or `meas`/`wrdata`
  into files and a small Python table for sweeps.
- Many runs in parallel: `sim_submit`. Sizing to specs: `study_start`. See the skill `iic-osic-sim-daemon`.

## 4. Layout
- **Scripted magic** (sky130, gf180; works for IHP too): PDK device generators
  (`magic::gencell sky130::sky130_fd_pr__nfet_01v8 …`), then place and route in Tcl. Run headless:
  `magic -dnull -noconsole -rcfile $MAGICRC script.tcl` and end scripts with `quit -noprompt`.
- **KLayout** with the PDK PCells (IHP `SG13_dev` library, gf180 and sky130 PCells), driven by Python:
  `klayout -z -t -r script.py` (or `-zz` with `-rd var=value` arguments).
- Render for inspection: a KLayout script that loads the GDS with the PDK `.lyp`, saves a PNG
  (`LayoutView.save_image`), then `view_image`.

## 5. DRC
```bash
magic -dnull -noconsole -rcfile $MAGICRC drc.tcl        # load cell; drc style drc(full); drc check; drc count total
klayout -b -r $PDKPATH/libs.tech/klayout/tech/drc/<deck> -rd input=top.gds -rd report=drc.lyrdb   # IHP / gf180 decks
```
Deck names and run options differ per PDK: look in `$PDKPATH/libs.tech/klayout/tech/drc` for a
`README.md` and `run_drc.py` (IHP: `run_drc.py`, `ihp-sg13g2.drc`, `rule_decks/`). For IHP the
KLayout deck is the reference.

## 6. LVS
```bash
magic … extract_lvs.tcl          # extract all; ext2spice lvs; ext2spice -o <cell>_ext.spice
netgen -batch lvs "<cell>_ext.spice <cell>" "<cell>_sch.spice <cell>" $NETGEN_SETUP lvs.rpt > netgen.log
grep -E 'Final result|match' netgen.log | tail -3      # want "Circuits match uniquely."
```
IHP, gf180, ics55, asap7: `klayout_lvs` runs the PDK's own deck against the `xschem_netlist(lvs=true)` netlist.

## 7. Parasitic extraction and post-layout simulation
magic: `extract do resistance; extract all; ext2sim labels on; ext2sim; extresist tolerance 10;
extresist all; ext2spice lvs; ext2spice cthresh 0; ext2spice extresist on; ext2spice -o <cell>_rcx.spice`
(C-only: skip the `extresist` lines). Simulate the extracted netlist with the same testbenches.
Compare schematic, C-only and RC results side by side: a difference that appears only with R points
at supply routing (IR drop), one that appears with C at node loading.

## 8. Report
Collect metrics into one JSON, generate plots with matplotlib, write the report on your side (LaTeX or
a doc). Cross-check every number in the text against the JSON with a script before delivering.
