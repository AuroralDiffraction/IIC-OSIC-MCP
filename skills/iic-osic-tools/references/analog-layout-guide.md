# Analog layout: how to do it right, and how to tell whether it is good

A summary of standard analog layout practice (Hastings, *The Art of Analog Layout*; Razavi ch. 19;
Pelgrom et al. 1989; university course notes and foundry/EDA guidance listed at the end), turned
into rules you can apply when generating layout with magic or KLayout and into checks you can run
with this MCP server. The PDK design rule manual always wins over anything here: DRC rules,
latch-up tap spacing, antenna ratios, density windows and current-density limits are numbers from
the PDK, not from this guide.

## 1. Before drawing: decide what must match, and how well

Layout effort goes where the schematic needs it. Mark in the schematic (or a note next to it):

| class | examples | what matters |
|---|---|---|
| voltage-matched pairs | differential input pair, comparator input, CMFB sense pair | V_T match (offset); use low V*, long L ("defensive biasing") |
| current-matched devices | mirrors, tail and load sources, DAC unit cells | β and V_T match at the operating V_GS; use larger V* and equal V_DS |
| ratioed devices | 1:N mirrors, binary-weighted arrays | built from identical unit devices, never one wide device vs one narrow |
| matched passives | resistor dividers, capacitor arrays (SAR DAC, SC filters) | unit elements, common centroid, dummies |
| sensitive nets | high-impedance nodes, inputs, references, bias lines | coupling to anything that switches |
| aggressors | clocks, digital buses, switching drivers, outputs with large swing | keep away from the sensitive nets |
| high-current nets | supplies, output stages | width for electromigration and IR drop |

Course notes based on Hastings grade the required matching: **minimal** (3σ offset > 10 mV, current
mismatch > 2 %) needs unit elements, matched orientation and a compact layout; **moderate** (> 2 mV,
> 0.1 %) needs most or all of the rules below; **precise** needs common-centroid layout that meets
coincidence, symmetry, dispersion, compactness and orientation. Use that to decide how far to go.

**Random mismatch sets a floor that layout cannot remove.** Pelgrom: σ(ΔV_T) = A_VT / √(W·L), so
quadrupling the gate area halves the mismatch. Check with Monte Carlo that the *schematic* meets the
offset spec before blaming layout; layout only has to avoid adding systematic error on top.

## 2. Matching rules for transistors

1. **Identical unit devices.** Same W, L, finger width and finger count per unit; build ratios from
   counts of units (1:4 = 1 unit vs 4 units). Never match a device to one of a different shape.
2. **Same orientation and same current direction.** Gates parallel, and the source→drain direction
   the same for matched fingers (S/D are not symmetric after implant tilt). In a folded/mirrored row,
   check that mirrored fingers still conduct the same way, or pair them so each device has equal
   numbers of both directions.
3. **Close together, in one compact block.** Gradients (oxide thickness, doping, stress,
   temperature) are smaller over short distances.
4. **Interdigitate** two devices along one axis (ABBA… or ABAB…) to cancel a linear gradient along
   that axis; **common centroid** (e.g. ABBA / BAAB in two rows) cancels linear gradients in both
   axes. Hastings' common-centroid rules:
   - *coincidence*: the centroids of the matched devices coincide;
   - *symmetry*: the array is symmetric about the axes of the centroid;
   - *dispersion*: segments of each device are spread through the array (ABAB beats AABB);
   - *compactness*: the array is as close to square as possible;
   - *orientation*: each device has equal numbers of segments in each orientation.
   A 2-D common centroid is not automatically better: unbalanced wiring and gate parasitics around it
   can cost more than the gradient it cancels. Balance the routing too (§4).
5. **Dummies at the ends of every matched row** (and of resistor/capacitor arrays): edge fingers
   see different etch, stress and implant than inner ones. Dummies are the same device, gate tied
   off (NMOS gate to the source rail/ground, PMOS to the supply), S/D tied so they cannot conduct.
   Count them in the device area budget.
6. **Layout-dependent effects (LDE)** in small nodes:
   - *Well proximity effect (WPE)*: transistors near a well edge get a shifted V_T from implant
     ions scattering off the resist sidewall; the shift is measurable more than 1 µm from the
     edge. Keep matched devices well inside the well and **at equal distance from every well edge**;
     never put one device of a pair near the edge and the other in the middle.
   - *Length of diffusion (LOD) / STI stress*: mobility and V_T depend on the distance from the gate
     to the end of the active area. Give matched devices identical diffusion extents (same number
     of fingers per diffusion, same end distances); dummies at the row ends make the inner devices
     see the same environment.
   - The open PDKs' BSIM4 models include some of these through SA/SB/SC instance parameters only
     when the extractor writes them; magic's extraction usually does not, so you cannot rely on
     post-layout simulation to show LDE: avoid it by construction.
7. **Nothing different above or beside one device of a pair.** No metal crossing one gate and not
   the other, no contacts or vias on one only, same poly extensions, same distance to the guard
   ring and to taps. Prefer no metal over matched gates at all.
8. **Thermal symmetry.** Keep matched devices away from hot spots (output stages, power devices),
   or place them on an isotherm (symmetric about the heat source).

## 3. Passive devices

- **Resistors**: unit segments of the same width and length, interdigitated or common centroid
  with dummy segments at both ends; avoid narrow widths (edge variation dominates); keep body
  contacts and the same well/substrate potential under matched resistors; no bends inside a matched
  segment (corners carry current unevenly and are poorly modelled).
- **Capacitors** (MIM/MOM): identical unit capacitors in a common-centroid array with a ring of
  dummies; route top and bottom plates the same way for every unit; know which plate is the
  sensitive one (keep the bottom plate, with its substrate parasitic, on the low-impedance node);
  shield the top plate routing from aggressors.

## 4. Routing and parasitics

1. **Symmetric routing for differential signals.** The two sides of a differential path get the
   same layers, lengths, widths, vias and neighbours. Unequal coupling converts common-mode noise to
   differential and shifts offset. Route as a pair, mirrored about the centre line of the circuit.
2. **Sensitive nets short, high in the stack or shielded**; cross aggressors at right angles, never
   run in parallel with them for long; insert a grounded wire (or a supply wire) between a sensitive
   net and an aggressor when they must run side by side.
3. **Minimize capacitance on high-impedance and high-speed nodes** (cascode nodes, outputs, the
   compensation node): short connections, upper metals, avoid wide metal over substrate.
4. **Gate resistance**: contact wide gates on both ends or use more, shorter fingers (thermal noise
   and RF gain); keep the same gate contacting on matched devices.
5. **Contacts and vias in parallel**, as many as fit, on every current-carrying connection; one
   via is a reliability and resistance risk.
6. **Fill**: automatic metal fill can add coupling and mismatch; use the PDK's fill-blockage layer
   over sensitive analog areas (and know that density rules still apply at chip level).

## 5. Wells, substrate, guard rings, latch-up

1. **Taps everywhere.** Substrate (p+) and well (n+) taps close to every transistor control the
   local body potential; the design manual gives a *maximum* tap-to-device distance for latch-up,
   but analog blocks want them much closer than that minimum.
2. **Guard rings** around sensitive blocks (a p+ ring tied to a quiet ground) and around aggressors
   (to collect injected carriers): connect them with a dedicated, low-impedance line, not through the
   circuit's signal ground; place them as close to the aggressor or victim as the rules allow. A
   guard ring only collects surface currents: noise travelling deep in the substrate passes under it,
   so distance and separate supplies matter too.
3. **Separate analog and digital supplies and grounds**, joined (if at all) at one point; keep the
   analog substrate contacts on the analog ground.
4. **Latch-up**: double guard rings (n+ in n-well around PMOS, p+ around NMOS) for devices near
   I/O or with large currents; follow the PDK spacing rules between NMOS and PMOS regions.

## 6. Supplies, current density, IR drop

- Size every supply and high-current wire for **electromigration** with the PDK's current-density
  limit per layer (mA per µm of width, depends on temperature and DC vs RMS current) plus margin.
  Analog circuits carry DC bias current for their whole life, so DC EM applies, not only to the
  power grid.
- Check the **IR drop**: R = R_sheet × length / width. A 10-square metal path at ~0.1 Ω/□ is ~1 Ω,
  i.e. 1 mV per mA; that is a systematic offset if it lands in one side of a mirror's source.
  Matched devices must see the same source resistance: route sources of a mirror from a common
  point (star) or with identical paths.
- Use wide metals, multiple vias, and several supply access points; put the rails on upper metals.

## 7. Antenna effect

During plasma etch, a long wire connected only to a gate collects charge and can damage the gate
oxide. Rules give a maximum ratio of conductor area (per layer, or cumulative) to connected gate
area. Fixes: route the connection so it jumps to the next metal up close to the gate (the long run is
then only connected to the gate once the upper layer exists), split long wires, or add a reverse-biased
antenna diode at the gate. Check with the PDK's antenna deck (KLayout DRC for IHP has `--antenna`;
LibreLane reports antenna violations for digital blocks; magic: `antennacheck` after extraction).

## 8. Floorplan and pins

Plan before placing: signal flow in one direction, inputs away from outputs, sensitive blocks away
from digital and from the I/O ring, matched structures in the middle of the block, power rails on
the edges, pins where the next level needs them and on the routing grid. Keep space for the guard
rings and for a later fix: a layout with zero slack cannot be repaired.

---

## 9. Is it good? A verification checklist with the native tools

Run these in order; each must be clean before the next means anything.

| # | check | tool | pass criterion |
|---|---|---|---|
| 1 | DRC with the sign-off deck | `magic_drc` (magic decks), `klayout_drc` (sky130 `sky130A_mr.drc`, gf180, IHP `run_drc.py`) | 0 violations. Density rules (e.g. IHP M1.j, TM1.c) are judged at chip level: for a block, rerun with density off (`options={"no_density": true}` on IHP) and record that they are deferred |
| 2 | antenna | IHP: `klayout_drc` with `options={"antenna": true}`; magic `antennacheck`; LibreLane metrics for digital | 0 violations |
| 3 | LVS | `xschem_netlist(lvs=true)` → `magic_extract(mode="lvs")` → `netgen_lvs` | "Circuits match uniquely", equal device and net counts, no property errors (W, L, nf, m) and pin list equivalent |
| 4 | visual review | `layout_render` (whole cell, then `layers=[...]` and `region=[...]` zooms) | §2–§8 by eye: rows and dummies, symmetry axis, guard rings closed, no metal over matched gates, supply widths, pins |
| 5 | parasitic symmetry | `magic_extract(mode="pex" or "rcx")` → `parasitic_report(pairs=[[...]])` | each matched pair within a few % in total C (tighter for precision nodes), and the coupling list shows *why* if not |
| 6 | post-layout performance | `ngspice_run` on the extracted netlist with the same testbench as pre-layout; `plot_waveforms` overlays | every spec still met at all corners; differences explained: GBW and phase margin drop with added C, slew with output C, offset only from asymmetry (pre-layout systematic offset should stay ~0) |
| 7 | post-layout mismatch | Monte Carlo on the extracted netlist (`background=true`) | 3σ offset / gain error within spec; close to the schematic Monte Carlo (layout added little) |
| 8 | reliability by hand | `layout_info` (widths), operating-point currents | supply and high-current wires below the PDK current density with margin; IR drop on mirror sources ≪ the mismatch budget |

**Reading a pre- vs post-layout comparison.** A degradation proportional to added capacitance on
the nodes you expect (output, cascode, compensation) is normal and the reason for the iteration. A
change that is *asymmetric* (offset, CMRR, PSRR, even-order distortion that was ideal before) points
to routing or LDE asymmetry: find it with `parasitic_report` and `layout_render`. A change in DC
operating point usually means a wrong connection that LVS cannot see (a bulk tied to the wrong
supply in a way that still matches the schematic) or IR drop: compare node voltages from `.op`.

**Red flags that a layout is bad even when DRC/LVS pass:**
- matched devices with different finger counts, orientations, or distances to the well edge;
- no dummies at array ends; dummies tied so they conduct;
- one side of a differential pair routed on a different layer, longer, or next to a clock;
- metal crossing one gate of a matched pair;
- a guard ring that is open or tied to the signal ground;
- single vias on supply or bias connections; minimum-width supply rails carrying mA;
- sensitive high-impedance nodes running long distances;
- matched resistors or capacitors without dummies, or with different plate routing.

## Sources

- A. Hastings, *The Art of Analog Layout* (Pearson, 3rd ed. 2023); summarized in UC Berkeley
  EE240 matching lecture notes (Niknejad, Boser): https://rfic.eecs.berkeley.edu/ee240sp06/pdf/topic17.pdf
- B. Boser, EE240B Layout lecture: https://www2-bsac.eecs.berkeley.edu/~boser/courses/240B/lectures/M14%20Layout.pdf
- D. Graham, Analog IC Layout (WVU): https://community.wvu.edu/~dwgraham/classes/ee551/slides/analog_layout.pdf
- M. Pelgrom et al., "Matching properties of MOS transistors", IEEE JSSC 24(5), 1989; IEEE TechNav summary: https://technav.ieee.org/topic/transistor-mismatch/
- Design & Reuse / eInfochips, layout matching techniques: https://www.design-reuse.com/article/61548-optimizing-analog-layouts-techniques-for-effective-layout-matching
- Well proximity and LOD effects: eeNews Europe, "Layout-dependent effects in analog design": https://www.eenewseurope.com/en/layout-dependent-effects-in-analog-design ; https://arxiv.org/pdf/2401.06508
- Cadence community blogs (M. Williams): wells, taps and guard rings https://community.cadence.com/cadence_blogs_8/b/cic/posts/analog-layout-wells-taps-and-guard-rings ; antenna effect https://community.cadence.com/cadence_blogs_8/b/cic/posts/analog-layout-stop-the-antenna-effect-from-destroying-your-circuit ; differential pairs https://community.cadence.com/cadence_blogs_8/b/cic/posts/balancing-analog-layout-parasitics-in-mosfet-differential-pairs ; post-layout simulation https://community.cadence.com/cadence_blogs_8/b/cic/posts/custom-ic-design-flow-methodology-post-layout-simulations-and-gdsii-generation
- Substrate noise and guard rings: https://hajim.rochester.edu/ece/sites/friedman/papers/PRIME_08.pdf
- Electromigration in analog circuits: J. Lienig, https://ifte.de/mitarbeiter/lienig/vlsi05.pdf ; https://arxiv.org/html/2603.14318v1
- Antenna effect: https://en.wikipedia.org/wiki/Antenna_effect
- Analog layout guide (TVIP workspace, Razavi ch. 19, Lienig/Scheible): https://neu-ucb-tvip.github.io/tvip-analog-workspace/Analog_Layout_Guide
