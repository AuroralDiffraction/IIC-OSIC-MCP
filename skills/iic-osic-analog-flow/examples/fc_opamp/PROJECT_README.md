# sky130 single-stage folded-cascode op amp

NMOS-input folded-cascode OTA with on-chip bias network (single 10 uA reference),
sky130A, VDD = 1.8 V, CL = 2 pF. Designed, simulated, laid out and verified in
IIC-OSIC-TOOLS (xschem, ngspice, magic, netgen, klayout).

| Metric (tt, 27 C)          | Schematic        | Post-layout (RC)  |
|----------------------------|------------------|-------------------|
| DC gain                    | 76.1 dB          | 76.1 dB           |
| GBW / PM                   | 49.4 MHz / 72.8° | 48.6 MHz / 71.6°  |
| Slew rate (rise/fall)      | 34.9 / 31.3 V/us | 34.6 / 30.4 V/us  |
| CMRR / PSRR+ / PSRR-       | 100 / 88 / 79 dB | 86 / 80 / 79 dB   |
| Offset sigma (MC, 200)     | 2.38 mV          | 2.25 mV           |
| Power (incl. Iref)         | 391 uW           | 390 uW            |
| 45 PVT corners: A0 / PM    | 70.4-78.0 dB / >= 71.1° | 70.2-78.0 dB / >= 69.9° |

Layout: 73.8 x 63.6 um, magic DRC (drc(full)) = 0 errors, netgen LVS: circuits match uniquely.

## Folder layout
```
env.sh                 source first (PDK = sky130A, paths)
scripts/
  design.py            topology + sizing (BASE, FINAL), quick OP / AC testbenches
  char.py              gm/Id device characterization          -> sim/char/
  optimize.py          channel-length optimization (sens|comb) -> sim/pre/opt/
  make_xschem.py       writes xschem/fc_opamp.sch, .sym, tb_fc_opamp.sch
  sims.py              full characterization suite on any netlist (AC, CMRR/PSRR,
                       swing, ICMR, transient, noise, 45 PVT corners, 200-run MC)
  build_layout.py      magic layout: device generation (gen) + placement/routing (build)
  run_job.sh           run a long job in the background with a log in logs/
xschem/                schematic, symbol, testbench, netlist/fc_opamp.spice
layout/                fc_opamp.mag (+ generated device cells), fc_opamp.gds,
                       drc.tcl, extract_lvs.tcl, extract_pex.tcl, write_gds.tcl
lvs/                   extracted + schematic LVS netlists, netgen report
pex/                   fc_opamp_rcx_sim.spice (R+C), fc_opamp_cx_sim.spice (C only)
sim/pre, sim/post      metrics.json + raw data of every testbench
report/data/           bundle.json (all report data)
```

## Re-running the flow
```bash
source /foss/designs/sky130_fc_opamp/env.sh
cd $PROJ/scripts
python3 make_xschem.py
cd $PROJ/xschem && xschem --rcfile xschemrc -q -x -n -s -o netlist fc_opamp.sch \
  && sed -i 's/^\*\*\.subckt/.subckt/; s/^\*\*\.ends/.ends/' netlist/fc_opamp.spice
cd $PROJ/scripts && bash run_job.sh sims_pre python3 sims.py $PROJ/xschem/netlist/fc_opamp.spice $PROJ/sim/pre
python3 build_layout.py gen && python3 build_layout.py build
cd $PROJ/layout && magic -dnull -noconsole -rcfile $MAGICRC drc.tcl          # -> drc_report.txt
magic -dnull -noconsole -rcfile $MAGICRC extract_lvs.tcl
cd $PROJ/lvs && netgen -batch lvs "fc_opamp_ext.spice fc_opamp" "fc_opamp_sch.spice fc_opamp" $NETGEN_SETUP lvs_report.txt
cd $PROJ/pex && magic -dnull -noconsole -rcfile $MAGICRC $PROJ/layout/extract_pex.tcl \
  && sed 's/fc_opamp_flat/fc_opamp/g' fc_opamp_rcx.spice > fc_opamp_rcx_sim.spice
cd $PROJ/scripts && bash run_job.sh sims_post python3 sims.py $PROJ/pex/fc_opamp_rcx_sim.spice $PROJ/sim/post
```
Open the design in the GUI tools:
```bash
cd $PROJ/xschem && xschem --rcfile xschemrc fc_opamp.sch
klayout -nn $PDKPATH/libs.tech/klayout/tech/sky130A.lyt $PROJ/layout/fc_opamp.gds
```
Notes: input common mode 1.1 V nominal (VDD - 0.7 V in the PVT sweep); the first layout
iteration (scripts/build_layout_v1.py) routed VDD/VSS as minimum-width trees and showed a
-2.26 mV systematic offset from unequal IR drops; the final layout uses metal-4 supply rails.
