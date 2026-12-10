# sky130_tele_ota: fully differential telescopic-cascode OTA with CMFB (sky130A)

Designed, laid out and verified with the `iic-osic-analog-flow` skill in IIC-OSIC-TOOLS.
Cell `tele_ota`, pins `vdd vss inp inn outp outn vocm ibias` (vod = outp − outn = +A·(inp − inn)).
Conditions: VDD 1.8 V, CL 2 pF per output, Iref 10 µA into `ibias`, VICM <<vicm>> V, VOCM = VDD/2 + 0.1 V.

## Results (tt, 27 °C)
| | schematic | RC-extracted |
|---|---|---|
| A0 | <<pre_A0>> dB | <<post_A0>> dB |
| GBW | <<pre_GBW>> MHz | <<post_GBW>> MHz |
| PM | <<pre_PM>>° | <<post_PM>>° |
| power | <<pre_P>> µW | <<post_P>> µW |
| CMFB loop T0 / f_u / PM (sch.) | <<cm_T0>> dB / <<cm_UGB>> MHz / <<cm_PM>>° | |
| slew rate (differential, 15–45 %) | <<pre_SR>> V/µs | <<post_SR>> V/µs |
| 0.1 % settling, 0.1 V step, unity-magnitude capacitive loop | <<pre_ts01>> ns | <<post_ts01>> ns |
| swing (gain ≥ A0/2) | ±<<pre_vod>> V diff | ±<<post_vod>> V diff |
| input CM range | <<pre_icmr_lo>>–<<pre_icmr_hi>> V | <<post_icmr_lo>>–<<post_icmr_hi>> V |
| noise white / 1 Hz–10 MHz | <<pre_vnw>> nV/√Hz / <<pre_vnint>> µVrms | <<post_vnw>> nV/√Hz / <<post_vnint>> µVrms |
| MC (200): offset σ | <<premc_vos_sd>> mV | <<postmc_vos_sd>> mV |
| MC: CMRR median / PSRR+ / PSRR− | <<premc_cmrr_med>> / <<premc_psp_med>> / <<premc_psn_med>> dB | <<postmc_cmrr_med>> / <<postmc_psp_med>> / <<postmc_psn_med>> dB |
| output CM error nominal / MC σ | <<pre_cme>> / <<premc_cme_sd>> mV | <<post_cme>> / <<postmc_cme_sd>> mV |
| 45 PVT corners: A0 | <<prec_A0min>>–<<prec_A0max>> dB | <<postc_A0min>>–<<postc_A0max>> dB |
| 45 PVT corners: GBW | <<prec_GBWmin>>–<<prec_GBWmax>> MHz | <<postc_GBWmin>>–<<postc_GBWmax>> MHz |
| 45 PVT corners: PM | <<prec_PMmin>>–<<prec_PMmax>>° | <<postc_PMmin>>–<<postc_PMmax>>° |

Layout <<area>> µm, 27 devices / 93 fingers, DRC 0 (magic drc(full)), LVS "Circuits match uniquely".

Open issues: input CM range is narrow (telescopic at 1.8 V); A0 < 80 dB in <<postc_n80low>> of 45 corners and
GBW < 70 MHz in <<postc_nlow>> hot <<postc_nlow_word>> (RC); output CM accuracy under mismatch (σ <<postmc_cme_sd>> mV) is limited by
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
