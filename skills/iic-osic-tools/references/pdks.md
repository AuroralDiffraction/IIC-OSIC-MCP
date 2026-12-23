# Open PDKs in IIC-OSIC-TOOLS (checked on 2026.11)

All under `$PDK_ROOT=/foss/pdks`. Select with `pdk=` on a tool call or
`source sak-pdk-script.sh <pdk> [<std-cell-lib>]` (then check `$PDK`, the script's exit status is
not meaningful). The MOSFET operating points below were simulated in ngspice 43 in the container with
exactly these lines (VGS ≈ 2/3 VDD, VDS = VDD, W = 1 µm, minimum L).

`pdk_info(pdk=…)` reads the same facts from the installed PDK (`what=` overview, devices, cells, layers,
sections; `find=` filters), so use it for anything not listed here.

## sky130A (SkyWater 130 nm, Apache-2.0)
```spice
.lib $PDK_ROOT/sky130A/libs.tech/ngspice/sky130.lib.spice tt      ; tt ss ff sf fs (+ ll hh … for R/C)
xm d g s b sky130_fd_pr__nfet_01v8 W=1 L=0.15 nf=1                ; µm units, W = total width
```
- Devices: `nfet_01v8`, `pfet_01v8`, `_lvt` variants, `nfet_g5v0d10v5` (5 V), `res_xhigh_po_*`,
  `cap_mim_m3_1`, all prefixed `sky130_fd_pr__`. Regular-Vt PMOS |Vth| ≈ 1 V at 1.8 V supply: it
  dominates analog topology choice.
- ngspice settings: `~/.spiceinit` in the container (`ngbehavior=hsa`, `ng_nomodcheck`); the PDK's
  `libs.tech/ngspice` has no `.spiceinit` in 2026.11. Keep `ngbehavior=hsa` if you write your own.
- magic `libs.tech/magic/sky130A.magicrc`, netgen `libs.tech/netgen/sky130A_setup.tcl`,
  xschem `libs.tech/xschem/xschemrc` (source it from a project xschemrc, don't copy it),
  KLayout `libs.tech/klayout/tech/sky130A.lyt|.lyp`.
- Std cells `sky130_fd_sc_hd` (also `hvl`), IO `sky130_fd_io`, SRAM macros `sky130_sram_macros`.
- Deep notes for analog work (model sections, junction geometry, OP parameter names, gencells): the
  iic-osic-analog-flow skill's `references/sky130-notes.md`.

## gf180mcuD (GlobalFoundries 180 nm MCU, Apache-2.0)
```spice
.include $PDK_ROOT/gf180mcuD/libs.tech/ngspice/design.ngspice
.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice typical   ; typical ff ss fs sf, plus res_/cap_/bjt_ sections
xm d g s b nfet_03v3 W=1u L=0.28u                                      ; SI units
```
- Devices: `nfet_03v3`/`pfet_03v3` (3.3 V), `nfet_05v0`/`pfet_05v0`, `nfet_06v0`/`pfet_06v0` (6 V), `nfet_06v0_nvt`, `_dss` variants, MIM caps in
  `sm141064_mim.ngspice`. The PDK `.spiceinit` is loaded through `SPICE_USERINIT_DIR`.
- `GF_PDK_OPTION=D` is set by the switch (KLayout warns without it). magic `gf180mcuD.magicrc`,
  netgen `gf180mcuD_setup.tcl`, KLayout DRC decks in `libs.tech/klayout/tech/drc`.
- Std cells `gf180mcu_fd_sc_mcu7t5v0` (default), `…mcu9t5v0`, `gf180mcu_as_sc_mcu7t3v3`; IO
  `gf180mcu_fd_io`, `gf180mcu_ocd_io`; SRAM `gf180mcu_fd_ip_sram`.

## ihp-sg13g2 (IHP 130 nm SiGe BiCMOS, Apache-2.0)
```spice
.lib cornerMOSlv.lib mos_tt          ; found through sourcepath set by the PDK .spiceinit
xm d g s b sg13_lv_nmos w=1u l=0.13u ng=1
```
- MOSFETs use the PSP 103 compact model loaded as OSDI (`libs.tech/ngspice/osdi`); the PDK
  `.spiceinit` (via `SPICE_USERINIT_DIR`) loads it and sets `sourcepath` to `libs.tech/ngspice/models`,
  so the bare `.lib cornerMOSlv.lib` works only with that environment. Other corner files:
  `cornerMOShv.lib` (3.3 V `sg13_hv_*`), `cornerHBT.lib` (`npn13G2`, `npn13G2l`, `npn13G2v`),
  `cornerRES.lib`, `cornerCAP.lib`, `cornerDIO.lib`. MOS sections `mos_tt mos_ss mos_ff mos_sf mos_fs` (list any file's sections with `grep -i '^\.lib' <file>`).
- 1.2 V core (`sg13_lv_*`, Lmin 0.13 µm), 3.3 V IO devices. 7 metals incl. 2 thick top metals: good
  inductors. Xyce, Qucs-S, VACASK, openEMS and Palace setups ship in `libs.tech`.
- Verification: magic `ihp-sg13g2.magicrc` and netgen `ihp-sg13g2_setup.tcl` exist, but the
  reference DRC and LVS are the KLayout decks in `libs.tech/klayout/tech/{drc,lvs}`. Use them for
  sign-off.
- Std cells `sg13g2_stdcell` (+ `_hv`), IO `sg13g2_io`, SRAM `sg13g2_sram`. The container's default PDK.
- Free/low-cost MPW tapeouts exist for this process; the JKU AMS chip template
  (github.com/iic-jku/ihp-sg13g2-ams-chip-template) is a complete Makefile flow for it.

## ihp-sg13cmos5l (IHP 130 nm CMOS, 5 metals, Apache-2.0)
Same MOS models and syntax as sg13g2 (`.lib cornerMOSlv.lib mos_tt`, `sg13_lv_nmos`), no HBTs.
Std cells `sg13cmos5l_stdcell`. KLayout DRC/LVS decks as for sg13g2.

## ics55 (ICsprout 55 nm, digital only)
No SPICE models (`SPICE_USERINIT_DIR` is unset), no magic/netgen setup: LibreLane with KLayout
streamout. Std cells `ICsprout55_SC9T_BASIC_{SVT,LVT,HVT}`. Licence: preview release for education and
research tapeouts; commercial mass production prohibited; its DRC/LVS decks are not foundry sign-off
(see `libs.tech/klayout/tech/LICENSE.icsprout55-openpdk`).

## asap7 (ASU/Arm 7 nm predictive FinFET)
Not manufacturable; for digital research and teaching. BSIM-CMG via OSDI (`libs.tech/ngspice/osdi`),
xschem symbols, LibreLane configs for `asap7sc7p5t` (+ `_lvt`, `_slvt`). No magic/netgen setup.
Licence BSD-3-Clause (BSIM-CMG ECL-2.0); the Calibre decks are not redistributable and not included.

## Quick lookups
`pdk_info` covers most of these; by hand:
```bash
ls $PDK_ROOT                                     # installed PDKs
cat $PDK_ROOT/versions.txt                       # tool versions recorded in the image
ls $PDKPATH/libs.tech/ngspice $PDKPATH/libs.ref  # models, libraries of the active PDK
ls $PDKPATH/libs.tech/xschem                     # symbol libraries (xschemrc sources them)
ls $PDKPATH/libs.tech/librelane/$STD_CELL_LIBRARY   # LibreLane std-cell config
```
