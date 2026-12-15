# Scripted layout, DRC, LVS, PEX (magic + netgen)

General analog layout practice (matching, dummies, LDE, symmetric routing, guard rings, EM/IR,
antenna) and the checklist for judging a layout are in the **iic-osic-tools** skill:
`references/analog-layout-guide.md`. This file documents how this kit builds and checks its layouts.

No analog layout generator is installed (no ALIGN or glayout; gdsfactory has no sky130 analog
pcells), so `$PROJ/scripts/build_layout.py` does it.

## build_layout.py
1. **gen**: writes `layout/gen.tcl`, one `magic::gencell` per device (w = W/nf per finger, l, nf,
   `viagt 100`), saved as `gen_<dev>.mag`, each using a generated `sky130_fd_pr__*_<hash>.mag` cell.
2. **build**:
   - parse each generated cell: S/D strips, top gate pads, guard-ring bar, extent, n-well;
   - place rows bottom → top (`CORE_ROWS`, `BIAS_ROWS`): core rows centred on x = 0, matched pairs
     mirrored (`transform -1 0 tx 0 1 ty`), bias block to the left;
   - add one merged n-well rectangle over all PMOS;
   - strap each terminal on metal2 with via1 on every strip or pad of that terminal:
     - D and S straps: if the strips are ≥ 4.8 µm tall, D at top − 2.1 µm and S 2.4 µm lower,
       so they can share a routing column; if 3.2–4.8 µm, near the top and bottom ends; otherwise both
       at the centre in different columns;
     - G strap over the top gate pads; B strap over the guard-ring bar;
   - choose an access column per terminal; straps may extend up to 2.4 µm sideways if they keep
     0.14 µm from other nets' metal2. At the access point: via2 + a 0.38 × 0.9 µm metal3 pad, plus a
     stub to the nearest grid row. Other nets are kept 1.2 µm away on metal3 in that column;
   - **supplies first**: metal4 rails three tracks wide at the bottom (VSS) and top (VDD). Supply
     terminals get up to `MAX_SUPPLY_EXTRA` + 1 parallel accesses each (3 originally, 7 in the FD kit) and route to their rail, then the signal nets
     route by bounding-box size. The maze router is A* on a 1 µm grid, metal3 vertical, metal4
     horizontal, via3 cost 4, one net per node per layer;
   - bridge same-net metal3 within access zones at the full 0.38 µm pad width (prevents notches);
   - I/O: metal4 pads on the boundary, labels with `port <n>` (n = order of the subckt pins:
     vdd = 1, vss = 2, inp = 3, inn = 4, out = 5, ibias = 6; FD: `PORTS = list(D.PINS)`). Supply ports
     are labelled on the rails. FD outputs sit at mirror-symmetric points beside the core (interior
     metal4 nodes are fine for LVS/PEX), so both outputs see the same routing;
   - write `layout/<cell>.mag` directly (paint sections, `use`/`transform`/`box`, labels), plus
     `build_info.json` and `terms.json`.
   Result for the 20-device reference: 73.8 × 63.6 µm, 17 nets, all routed, < 1 s.

## Rules that shaped the router (magic drc(full), sky130A)
| item | rule (µm) | implementation |
|---|---|---|
| via1 | 0.26 square; m1 and m2 enclosure 0.03 in one direction | oriented m1 patch: 0.26×0.32 on vertical strips, 0.32×0.26 on horizontal pads; m2 straps 0.32 tall, ends ≥ 0.07 past the via |
| via2 | 0.28; m2 enclosure 0.045 in one direction; m3 0.025 all round | strap extends ≥ 0.1 past the via in x; m3 pad 0.38 wide |
| via3 | 0.32; m3 0.03 in one direction; m4 0.005 | m3 and m4 pads 0.38 |
| m3 / m4 | width 0.3, spacing 0.3, **min area 0.24 µm²** | 1 µm pitch; access pads 0.38 × 0.9 (area); no single-via islands |
| m1 / m2 | width 0.14, spacing 0.14 | gate-pad via1 to S/D strip end = 0.145 (passes, tight) |

DRC history: 2784 errors (via1 enclosure on 0.23 µm strips and pads, plus 0.30 µm m2 straps)
→ 24 (metal3 notch between two same-net pads joined by a narrower wire) → 0.
`layout/drc.tcl` prints `DRC_TOTAL n` and `DRC_TYPE count :: why` and writes `drc_report.txt`
with coordinates in µm.

## LVS
`extract_lvs.tcl` runs `extract all; ext2spice lvs; ext2spice -p ext -o $PROJ/lvs/<cell>_ext.spice`.
The schematic side comes from design.py: `X<dev> d g s b sky130_fd_pr__nfet_01v8 L= W= nf= m=1`.
`netgen -batch lvs "<ext> <cell>" "<sch> <cell>" $NETGEN_SETUP lvs_report.txt`: generated cells are
flattened, fingers merge in parallel, and the result should read "Circuits match uniquely", with no lines
mentioning "property" in the report.

## Parasitic extraction
`extract_pex.tcl` must run **from the pex folder** (`cd $PROJ/pex; addpath $PROJ/layout`).
`extract path` was not honoured, so the `.ext` files landed elsewhere and `ext2spice -o` silently
wrote nothing. Steps: `flatten <cell>_flat`, `extract do local`, `extract all`, `ext2sim`,
`extresist tolerance 10`, `extresist all`, `ext2spice lvs`, `ext2spice cthresh 0`,
`ext2spice extresist on` → `<cell>_rcx.spice`; then `extresist off` → `<cell>_cx.spice`.
Rename `<cell>_flat` to `<cell>` for simulation. Reference: 81 fingers, 331 C, 495 R. Folding nodes
about 40 fF, output about 21 fF.

Extracted supply nets contain kΩ–MΩ resistors (well and tap paths). They carry no DC current and
turned out to be harmless: shorting only the > 1 kΩ supply resistors changed nothing.

## The supply-routing lesson
The first layout routed VDD/VSS like signals (minimum-width trees, single vias). The C-only extraction
matched the schematic exactly, but the RC extraction showed −2.26 mV systematic offset, CMRR 68.7 dB and
PSRR+ 66.3 dB (schematic: 0.06 mV, 100.4 dB, 88.1 dB).
- `diag_rpwr.py` (short all supply R / only > 1 kΩ / none) pinned it to the ordinary routing resistance.
- `diag_ir.py` showed mirror-source IR drops of 0.96–3.17 mV (M9/M10) and 2.25–3.20 mV (M3/M4),
  unequal between the halves.
- Rails plus supply-first routing plus parallel accesses brought the drops to about 0.2 mV and matched
  within µV. Offset became −0.18 mV, CMRR 85.6 dB, PSRR+ 79.7 dB. Always compare C-only and RC
  extractions; a difference points at resistance.

## Rendering and known limitations
- `klayout -z -r scripts/render_layout.py` writes `report/figs/layout_full.png` (sky130A.lyp is at
  `libs.tech/klayout/tech/`).
- Matched pairs are mirror-symmetric, not common-centroid, with no dummies. Each device has its own guard
  ring (area cost). The input pair is not interdigitated. These are the next layout improvements.

## Fully differential layout (telescopic OTA, 27 devices)
- Rows bottom → top: [MC0B, M0, MC0A], [MC4, MC3, M1, M2, MC1, MC2], [M3, M4], [M5, M6],
  [M7A, M7B, MCD1, MCD2, M8B, M8A]; bias block on the left (NMOS rows 0–1, PMOS rows 3–4), 6 µm gap
  between the NMOS and PMOS halves. CMFB sense pairs flank the input pair on the side of the output
  they sense, so both outputs load the same.
- LVT devices: `gencell sky130::sky130_fd_pr__nfet_01v8_lvt` with the same parameters; parsing,
  placement and LVS work unchanged (netgen setup knows the model).
- First build DRC-clean and LVS-clean: 82.5 × 80.9 µm, 21 nets, 93 fingers, 27 devices after merging.
- Supply IR drop under the 14-finger, gm/Id 16 tail (140 µA) raised the output-CM error in the RC
  extraction from 5.9 to 14.6 mV. `diag_rpwr.py` with VDD and VSS shorted separately pointed at VSS.
  `MAX_SUPPLY_EXTRA = 6` (52 instead of 38 VSS access points) brought it to 11.3 mV; the rest is the
  tail's own source strap (~0.6–0.76 mV drop vs 0 at its reference diode). Next step: place MB1 beside
  M0 or widen the source strap.
- Keep the first layout's extracted netlists (`pex/v1/`) before rebuilding, for the comparison.
