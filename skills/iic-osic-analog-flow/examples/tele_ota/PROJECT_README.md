# sky130_tele_ota: fully differential telescopic-cascode OTA with CMFB (sky130A)

Designed, laid out and verified with the `iic-osic-analog-flow` skill in IIC-OSIC-TOOLS.
Cell `tele_ota`, pins `vdd vss inp inn outp outn vocm ibias` (vod = outp − outn = +A·(inp − inn)).
Conditions: VDD 1.8 V, CL 2 pF per output, Iref 10 µA into `ibias`, VICM 0.9 V, VOCM = VDD/2 + 0.1 V.

## Results (tt, 27 °C)
| | schematic | RC-extracted |
|---|---|---|
| A0 | 82.8 dB | 82.9 dB |
| GBW | 87.0 MHz | 84.9 MHz |
| PM | 80.7° | 80.2° |
| power | 342 µW | 338 µW |
| CMFB loop T0 / f_u / PM (sch.) | 73.8 dB / 7.76 MHz / 76.3° | |
| slew rate (differential, 15–45 %) | 49.3 V/µs | 47.9 V/µs |
| 0.1 % settling, 0.1 V step, unity-magnitude capacitive loop | 37.5 ns | 38.6 ns |
| swing (gain ≥ A0/2) | ±0.40 V diff | ±0.40 V diff |
| input CM range | 0.84–1.02 V | 0.86–1.04 V |
| noise white / 1 Hz–10 MHz | 9.23 nV/√Hz / 36.9 µVrms | 9.29 nV/√Hz / 37.0 µVrms |
| MC (200): offset σ | 1.16 mV | 1.18 mV |
| MC: CMRR median / PSRR+ / PSRR− | 76.3 / 90.3 / 76.9 dB | 75.4 / 90.4 / 75.3 dB |
| output CM error nominal / MC σ | 5.9 / 18.8 mV | 11.3 / 17.1 mV |
| 45 PVT corners: A0 | 72.8–86.3 dB | 72.9–86.4 dB |
| 45 PVT corners: GBW | 69.6–102.7 MHz | 68.1–100.1 MHz |
| 45 PVT corners: PM | 80.5–81.0° | 80.0–80.5° |

Layout 82.5 × 80.9 µm, 27 devices / 93 fingers, DRC 0 (magic drc(full)), LVS "Circuits match uniquely".

Open issues: input CM range is narrow (telescopic at 1.8 V); A0 < 80 dB in 17 of 45 corners and
GBW < 70 MHz in 6 hot corners (RC); output CM accuracy under mismatch (σ 17.1 mV) is limited by
the CMFB transconductance; residual source-strap IR drop in the Vbn-biased devices (put MB1 beside M0);
mirror-symmetric, not common-centroid, matching.

## Rerun
```bash
source /foss/designs/sky130_tele_ota/env.sh; cd $PROJ/scripts
python3 design.py op        # also: ac, cm (CMFB loop gain), corners (7-corner check)
python3 tune_bias.py; python3 tune_vbnc.py         # bias-diode corner sweeps (detached: run_job.sh)
python3 optimize.py sens; python3 optimize.py comb # gain optimization (detached)
python3 make_xschem.py && cd ../xschem && xschem --rcfile xschemrc -q -x -n -s -o netlist tele_ota.sch \
  && sed -i 's/^\*\*\.subckt/.subckt/; s/^\*\*\.ends/.ends/' netlist/tele_ota.spice && cd ../scripts
bash run_job.sh sims_pre python3 sims.py $PROJ/xschem/netlist/tele_ota.spice $PROJ/sim/pre   # ~15 min
python3 build_layout.py gen; bash run_job.sh layout bash layout_flow.sh                         # build, DRC, LVS, GDS, PEX
bash run_job.sh sims_post python3 sims.py $PROJ/pex/tele_ota_rcx_sim.spice $PROJ/sim/post       # ~1 h
python3 diag_rpwr.py; python3 diag_ir.py                                                         # post-layout diagnostics
python3 report_data.py && python3 export_bundle.py                                               # report data
```
Report source (built on Claude's side): `report/` in the delivered zip (`plots.py`, `gen_tex.py`,
`main_template.tex`, `schematic.tex`).
