# sky130 notes (as installed in IIC-OSIC-TOOLS)

## Paths and setup
- PDK: `/foss/pdks/sky130A` (also sky130B, gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l, asap7, ics55).
- ngspice library: `.lib /foss/pdks/sky130A/libs.tech/ngspice/sky130.lib.spice tt`. Sections:
  tt ss ff sf fs, plus ll hh hl lh and sf_*/ff_* variants.
- ngspice settings (`ngbehavior=hsa`, `ng_nomodcheck`, KLU) must be active, or model loading is slow
  or fails. In IIC-OSIC-TOOLS 2026.11 they come from `~/.spiceinit` (`/headless/.spiceinit`); the
  sky130A `libs.tech/ngspice` folder has no `.spiceinit` of its own. Keep `SPICE_USERINIT_DIR` set
  anyway (other PDKs need it).
- magic: `magic -dnull -noconsole -rcfile $PDKPATH/libs.tech/magic/sky130A.magicrc script.tcl`
  (end scripts with `quit -noprompt`). netgen setup: `$PDKPATH/libs.tech/netgen/sky130A_setup.tcl`.
- xschem symbols: `$PDKPATH/libs.tech/xschem/sky130_fd_pr/{nfet,pfet}_01v8.sym`.

## Device instance (SPICE, µm units, W = total width)
```
XM1 d g s b sky130_fd_pr__nfet_01v8 L=1 W=32 nf=4 ad=.. as=.. pd=.. ps=.. nrd=.. nrs=.. sa=0 sb=0 sd=0 mult=1 m=1
```
Junction geometry, as in the xschem symbols (wf = W/nf): ad = ⌊(nf+1)/2⌋·wf·0.29,
as = ⌊(nf+2)/2⌋·wf·0.29, pd = 2⌊(nf+1)/2⌋(wf+0.29), ps = 2⌊(nf+2)/2⌋(wf+0.29), nrd = nrs = 0.29/W.

Operating-point parameters: `@m.<inst path>.msky130_fd_pr__nfet_01v8[gm]`, e.g.
`@m.xop.xm1.msky130_fd_pr__nfet_01v8[vdsat]` for device M1 inside instance XOP (all lowercase).
Useful parameters: id gm gds vth vdsat vds vgs cgg.

## Measured device data (tt, 27 °C, W = 4 µm, |VDS| = 0.6 V)
| dev | L (µm) | Vth (V) | Jd @ gm/Id=12 (µA/µm) | gm/gds @12 | fT @12 (GHz) |
|---|---|---|---|---|---|
| nfet | 0.15 | 0.72 | 16.9 | 17 | 43 |
| nfet | 0.5 | 0.63 | 5.74 | 94 | 4.1 |
| nfet | 1 | 0.59 | 2.87 | 125 | 1.0 |
| nfet | 2 | 0.55 | 1.60 | 166 | 0.28 |
| pfet | 0.5 | 0.98 | 1.33 | 97 | 1.0 |
| pfet | 1 | 1.01 | 0.68 | 273 | 0.27 |
| pfet | 2 | 1.03 | 0.34 | 454 | 0.07 |

- **|Vth,p| ≈ 1.0 V** is the headroom problem at 1.8 V. A PMOS current source plus PMOS cascode
  stack needs Vsg ≈ 1.2 V each, leaving about 0.3 V for the source's Vsd. The cascode bias Vbpc ends up
  near 0.25 V, so the NMOS sink generating it needs low Vdsat (use gm/Id ≈ 13 for the NMOS bias family).
- pfet_01v8 at L = 0.15 gives odd data (different bin). Avoid it for analog.
- pfet_01v8_lvt: Vsg 0.61 V instead of 1.14 V at 50 µA (W/L = 20/0.5), but gm/gds is only about 21 there,
  against 127 for regular Vt. It relieves headroom at a large cost in cascode gain. lvt Lmin is 0.35 µm.
- NMOS shows reverse short-channel Vth: higher at L = 0.15.
- **nfet_01v8_lvt** (VSB = 0.25 V, VDS = 0.6 V): VGS at gm/Id 8 / 10 / 12 = 0.785 / 0.735 / 0.700 V (L = 0.5),
  0.755 / 0.705 / 0.665 V (L = 1), 0.735 / 0.685 / 0.645 V (L = 2); regular nfet is ≈ 0.12 V higher at the same
  point. Jd is similar to regular Vt. Used for CMFB sense pairs whose gates sit at Vocm ≈ 0.9–1.1 V.
- **PMOS gm/Id saturates near 16** (weak inversion is reached at much lower current density than NMOS).

## Corners and mismatch
- PVT used: {tt, ss, ff, sf, fs} × {−40, 27, 125 °C} × {1.62, 1.8, 1.98 V} = 45 runs. For the FD telescopic,
  VICM was fixed at 0.9 V and VOCM = VDD/2 + 0.1 V (midway between the ground- and VDD-referred limits).
  For a folded
  cascode, the output's upper limit is VDD-referred, so let VCM track the supply (VDD − 0.7 V). With a fixed
  1.1 V CM, the 1.62 V / 125 °C corners push the output cascode into triode (A0 fell to about 50 dB).
- Mismatch Monte Carlo: `sky130.lib.spice` sets `mc_mm_switch=0` in every section. Create a copy of
  the tt section with `.param mc_mm_switch=1` (sims.py writes `$PROJ/scripts/tt_mm.lib.spice`) and run each
  sample as a separate ngspice process with `.option seed=<n>`. Mismatch is per instance, so the
  extracted per-finger netlist works too. Reference: σ(Vos) = 2.4 mV for a W/L = 32/1 input pair.

## Magic device generator (gencell)
```tcl
set p [sky130::sky130_fd_pr__nfet_01v8_defaults]
dict set p w 8 ; dict set p l 1 ; dict set p nf 4 ; dict set p viagt 100
magic::gencell sky130::sky130_fd_pr__nfet_01v8 IM1 {*}$p
```
- **`w` is the width per finger.** SPICE W is the total (W = w·nf).
- Defaults: guard ring on (contacts on all sides), `topc 1 botc 1` (gate contacts top and bottom per finger),
  `full_metal 1` (metal1 over each S/D column), `doports 1`. `viagt 100` adds an mcon + metal1 bar over the
  top guard-ring segment, which gives a body terminal to strap to.
- Generated cell: units are 200 per µm (`magscale 1 2`). `FIXED_BBOX` is the guard-ring centreline. S/D
  columns are `viali` (mcon) rects of height ≥ 0.3 µm and alternate D, S, D, … from the left (labels
  D0, S1, …). Gate pads are short `viali` rects above (and below) the strips. The guard-ring top
  `viali` sits at the FIXED_BBOX top. Identical parameters reuse one cell (20 devices → 10 cells).
- PMOS cells include their own n-well, overhanging about 0.27 µm. Paint one n-well over all PMOS to
  merge them.
