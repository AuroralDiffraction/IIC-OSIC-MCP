# Errors and symptoms: what they mean and how to fix them

The entries marked **(seen)** occurred while building the reference designs. The others are common
messages from the same tools, explained from general experience.

## MCP / container
Generic MCP, container and PDK errors are in the **iic-osic-tools** skill's `references/troubleshooting.md`. Flow-specific ones:

| message or symptom | meaning | fix |
|---|---|---|
| python `KeyError: 'v(xop.x)'` after `tb_op` **(seen)** | the value wasn't printed or parsed | print one vector per line; internal nodes need the `xop.` prefix |
| `metrics.json` lacks `mc` (or `corners`), log has no `DONE` **(seen)** | the detached job died when the session paused or the container restarted | re-launch the suite; always check `DONE rc=0` and the expected keys before using results |
| op-point parse returns nothing for some devices **(risk, avoided)** | the regex expects `msky130_fd_pr__nfet_01v8[` but the device is `…_lvt` | accept `(?:_lvt)?` in every `@m.…` regex; build names with `model(m)` |

## ngspice
| message or symptom | meaning | fix |
|---|---|---|
| `Warning: m=xx on .subckt line will override multiplier m hierarchy!` **(seen)** | sky130 model wrapper note | harmless |
| `Error: k.msky130_fd_pr__pfet_01v8[id]: no such variable` / `vector n is not available` **(seen)** | a `.control` `foreach` variable was not expanded inside a `save` line | generate the `.save` lines in Python |
| `@m…[gm]` values identical at every sweep point **(seen)** | the device parameter wasn't saved, so wrdata repeats the last OP value | add `.save @m.<path>.msky130_fd_pr__nfet_01v8[gm] …` to the netlist |
| `Error: Could not find include file <x>.save` **(seen, IHP example)** | the IHP testbench expects a generated `.save` file | create it from the IHP menu, or an empty file for batch runs |
| `Could not find model` / `unknown subckt sky130_fd_pr__…` | `.lib` missing, wrong section, or a typo in the model name | `.lib $PDKPATH/libs.tech/ngspice/sky130.lib.spice tt`; names like `sky130_fd_pr__nfet_01v8` |
| `unknown subckt fc_opamp` with an xschem netlist **(seen as a risk)** | xschem wrote `**.subckt` (commented) | `sed -i 's/^\*\*\.subckt/.subckt/; s/^\*\*\.ends/.ends/'` |
| `too few/many parameters for subcircuit` | pin count or order mismatch (for example an extracted netlist with extra ports) | check the `.subckt` line; set magic `port` indices in the layout labels; rename `<cell>_flat` |
| `meas … failed` / measurement missing **(seen: GBW = None)** | the condition was never met (gain never crosses 0 dB, the sweep is too narrow) | look at the OP first: if A0 is negative the amplifier is not biased; widen the sweep |
| `meas tran … deriv … when` gives nothing **(seen)** | quirk of combining `deriv` and `when` | compute slew from `wrdata` in Python |
| servoed DC sweep of the output jumps to nonsense values mid-sweep (vod −1.5 V, vx inconsistent) **(seen)** | non-convergence at a sweep point, made worse by `reltol=1e-7 abstol=1e-16`; ngspice keeps going | don't sweep: unroll `alter vd = x; op; ac lin 1 10 10` per point (see fully-differential.md) |
| slew rate of 234 V/µs where I_tail/C predicts ~54 **(seen)** | peak derivative caught the capacitive feedthrough jump of the input edge (Cs→Cf) | use the 15–45 % slope of the transition; 10–90 % underestimates when the step is only partly slew-limited |
| swing range of 20 mV **(seen)** | the gain array was garbage from the failed DC sweep above | print the raw sweep before trusting a derived range |
| FD CMRR/PSRR of 220–250 dB **(seen)** | the schematic is perfectly symmetric: dm transfer is numerical noise | report Monte Carlo (mismatch) CMRR/PSRR; the nominal post-layout value reflects layout asymmetry only |
| CM equivalent PM printed as exactly 76.3° **(seen)** | no overshoot: ζ = 1 caps the overshoot → PM formula | report "no overshoot", or use the double-injection loop gain |
| `alter` of an AC magnitude does nothing **(risk)** | wrong syntax | `alter @vname[acmag] = 1` for AC, `alter vname = 0.5` for DC (both work in batch) |
| `Timestep too small` / `gmin stepping failed` / `source stepping failed` | the DC or transient solution doesn't converge | look for a floating node (missing bias, wrong pin order); an ideal current source into a high-impedance node needs a DC path or `.nodeset`; close the loop for OP (inductor feedback); `.option gmin=1e-12 reltol=1e-3`, `method=gear`; ramp the sources |
| run takes minutes | RC netlist (~500 R) or a big Monte Carlo | expected; detach with `run_job.sh`, parallelise with `ProcessPoolExecutor` |

## Circuit symptoms (read the OP table first)
| symptom | likely cause | where to look |
|---|---|---|
| A0 hugely negative (e.g. −98 dB) **(seen)** | input pair carries no current: tail gate on an undriven net | `design.py op`: Id ≈ 0 for M1/M2/M0; check `TOPO` net names (`vbn` vs `ibias`) |
| FD output CM pinned near a rail, or CM error of hundreds of mV at low input CM **(seen)** | tail current source in triode (input CM too low), so the PMOS loads win; or CMFB sign wrong | check the tail margin; CMFB sign: CM up must reduce the PMOS current (drive the loads from the vocm-side diode) |
| FD output CM error of 5–25 mV that does not shrink with more CM loop gain **(seen)** | error = ΔI/(k·gm_c): set by the CMFB transconductance, not the loop gain | raise the CMFB-controlled current share or sense-pair gm/Id; or accept (it is a CM offset) |
| worst-corner A0 only at ss/125 °C/1.62 V, cascode margin ≈ 0.1 V **(seen)** | strongly inverted cascode-bias diode tracks mobility, not VGS | stacked moderate-inversion diodes (`tune_vbnc.py`) |
| xschem netlist has one device fewer than TOPO **(seen)** | device missing from `PLACE` in make_xschem.py | count `^X` lines against `len(TOPO)` after every netlist |
| a device with Vds − Vdsat < 0 **(seen)** | triode: bias voltage wrong for that corner | change the bias-diode W/L (e.g. Vbpc diode L), or the gm/Id of the device below |
| a bias sink in triode (MB4) **(seen)** | cascode bias too close to the rail (PMOS Vth ≈ 1 V) | lower the Vdsat of the NMOS bias family (gm/Id ≈ 13); rebalance with the diode L |
| gain collapses only at VDD − 10 % and 125 °C **(seen)** | output at the top of its swing (fixed VCM) | let VCM track VDD in corner runs, or lower VCM |
| Monte Carlo σ = 0 | mismatch disabled | use the `tt_mm` library with `mc_mm_switch=1` and a different `.option seed` per run |
| post-layout offset, CMRR or PSRR bad but the C-only extraction is fine **(seen)** | supply IR drop that differs between matched devices | `diag_rpwr.py` / `diag_ir.py`; use supply rails and parallel vias |
| FD post-layout CM error larger than C-only (5.9 → 14.6 mV) **(seen)** | VSS IR drop under the wide tail (gm/Id 16): ~0.8 mV less VGS, 1.3 % less tail current | shorting VSS R alone restores it; raise `MAX_SUPPLY_EXTRA` (2 → 6 gave 11.3 mV); next step: put the reference diode next to the tail |
| post-layout PM noticeably lower | large cap on the folding or mirror node | check `pex_c` in the bundle; shorten the routes, shrink cascode W·L |

## xschem
| message or symptom | meaning | fix |
|---|---|---|
| netlist lines `*  M3 -  pfet_01v8  IS MISSING !!!!` **(seen)** | symbol library not found: the PDK xschemrc was copied rather than sourced | project xschemrc: `source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc` then append the project directory |
| `--tcl 'set top_subckt 1'` has no effect **(seen)** | variable overridden after rc loading | post-process the netlist with sed |
| alert `Unable to open file: …/2500x1250+0+0` **(seen)** | unknown option taken as a file name | no `--geometry`; use `set initial_geometry {WxH+X+Y}` in xschemrc |
| `--svg` writes an almost empty file, `--png` hangs **(seen)** | export needs a drawn window | open the GUI with `launch_gui` and use `screenshot` |
| labels overlapping in a generated schematic **(seen)** | devices too close in `PLACE` | widen the spacing; it is cosmetic (the netlist is unchanged) |

## magic
| message | meaning | fix |
|---|---|---|
| `Couldn't find a cell use named "0"` **(seen)** | `magic::gencell` returns a status, not the instance | ignore; find the cell name in the saved `.mag` (`use` line) |
| `Timestamp mismatches found in these cells` **(seen)** | cells regenerated after the parent was saved | harmless; `writeall force` or ignore |
| `snap setting is also changing units`, `types not handled by extraction: ubm`, `Moving label "B"…`, `RLIMIT_NOFILE` **(seen)** | informational | ignore |
| `ext2spice` reports finished but no file appears **(seen)** | `extract path` not honoured, so `.ext` files went elsewhere | `cd` into the output folder in the Tcl script and use `addpath` for the source cells |
| `Nets output: 8 (0.47)` from extresist **(seen)** | only nets above the tolerance get RC networks | normal |
| `This option has been deprecated and is unused` **(seen)** | an ext2spice option is ignored | harmless |

### DRC messages (magic `drc(full)`)
| rule text | cause | fix |
|---|---|---|
| `Metal1 overlap of Via1 < 0.03um in one direction (via.5a - via.4a)` **(seen, 2698×)** | a 0.26 µm via1 on 0.23 µm metal1 strips or pads | add a metal1 patch enclosing the via by 0.03 µm along the feature |
| `Metal2 overlap of Via1 < 0.03um in one direction (met2.5 - met2.4)` **(seen, 404×)** | metal2 strap 0.30 µm tall, or ends too close to the via | straps 0.32 µm tall, extend ≥ 0.07 µm past the end vias |
| `Metal3 spacing < 0.3um (met3.2)` **(seen)** | often a *notch*: two same-net 0.38 µm pads joined by a narrower 0.30 µm wire less than 0.3 µm apart | fill between same-net pads at full pad width; for different nets, keep 1.2 µm column keep-out |
| `Metal3 minimum area < 0.24um^2 (met3.6)` | lone via2/via3 island | make the pad at least 0.38 × 0.65 µm, or route through it |
| `Metal3 overlap of via2 < 0.025um (met3.4)` | metal3 pad narrower than 0.33 µm around via2 | 0.38 µm pads |
| `via2 width < …` / `Via1 width < …` | contact drawn smaller than 0.28 / 0.26 µm | draw contacts at full size (magic generates the cuts) |
| `N-well spacing < 1.27um` | two separate n-wells close together | paint one merged n-well over all PMOS |
| `N-well overlap of P-diffusion < 0.18um`, `Diffusion to N-well spacing` | well edge too close to devices | enlarge the well; keep NMOS ≥ 2 µm from it |
| `Poly spacing`, `Diffusion spacing` between adjacent gencells | devices placed too close | keep ≥ 1.6 µm between device extents (or abut guard rings exactly) |

Unmarked rows paraphrase the rule; magic's exact wording may differ. Read `drc_report.txt` (coordinates in µm) and map them to features with `terms.json` (terminal, net,
access column) before changing the generator.

## netgen LVS
| result | meaning | fix |
|---|---|---|
| `Circuits match uniquely.` and no property *errors* **(seen)** | pass. One line `Resolving symmetries by property value.` is normal | none |
| `Flattening unmatched subcell …` **(seen)** | generated device cells are flattened | normal |
| device counts differ | a strap missed a strip (open finger) or a device wasn't placed | check the via1 positions against the strips; the parallel fingers merge only if all are connected |
| net counts differ, or `Netlists do not match` | short (two nets merged) or open (one net split) | the report lists unmatched nets; check router occupancy at that location and any strap extensions into neighbours |
| `Property errors were found` | W, L or nf differ | magic `w` is per finger, so the schematic needs the total W; check nf |
| pins mismatch, or an extra `VSUBS` pin | substrate not tied to a labelled net, or port labels missing | connect guard rings to vss; label ports with indices 1…n |

## LaTeX (report)
| message | fix |
|---|---|
| `IEEEtran.cls not found` | `sudo -n apt-get update -q && sudo -n apt-get install -y -q --no-install-recommends texlive-publishers` |
| `E: Package 'texlive-publishers' has no installation candidate` **(seen)** | stale apt lists in Claude's sandbox | run `sudo -n apt-get update` first (≈ 40 s) |
| `siunitx Error: Invalid number '73.8 x 63.6'` | `$73.8\times63.6$\,\si{\micro\meter}` |
| `Misplaced \noalign` at `\bottomrule` | an `\input` of table rows; inline them; check the column count |
| `Overfull \hbox` | split the equation (`align`), `\footnotesize` the table, smaller `\tabcolsep` |
- **`GAIN_CL` ≈ −1 from the FD transient although vod/vid = +1** (kit sims.py before 1.1.0 final):
  the formula assumed an inverting loop. With Cs from sp to inp and Cf from outn to inp, each half
  inverts and the differential gain is +1 (on the first edge sp rises and vod rises by the full
  step). Fixed to `step/amp`; the edge keys `fall`/`rise` name the source sn edge. Check a sign
  against the waveform before writing it into prose.
