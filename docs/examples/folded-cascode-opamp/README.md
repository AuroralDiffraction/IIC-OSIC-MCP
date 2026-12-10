# Example analog workflow: single-ended folded-cascode op amp (sky130A)

The single-ended counterpart of the [telescopic OTA example](../telescopic-ota/README.md), built
with the iic-osic-analog-flow skill's single-ended kit (`skills/iic-osic-analog-flow/scripts/kit`)
alone. Reference project: `skills/iic-osic-analog-flow/examples/fc_opamp/`. The IEEE-style report the
AI agent wrote: [`fc_opamp_report.pdf`](fc_opamp_report.pdf) (source:
`skills/iic-osic-analog-flow/assets/report_template/`).

NMOS-input folded-cascode OTA with an on-chip bias network from a single 10 µA reference; sky130A,
VDD = 1.8 V, CL = 2 pF; 20 devices, pins `vdd vss inp inn out ibias`.

| metric (tt, 27 °C) | schematic | post-layout (RC) |
|---|---|---|
| DC gain | 76.1 dB | 76.1 dB |
| GBW / PM | 49.4 MHz / 72.8° | 48.6 MHz / 71.6° |
| slew rate (rise / fall) | 34.9 / 31.3 V/µs | 34.6 / 30.4 V/µs |
| CMRR / PSRR+ / PSRR− | 100 / 88 / 79 dB | 86 / 80 / 79 dB |
| offset σ (200-run Monte Carlo) | 2.38 mV | 2.25 mV |
| power (incl. Iref) | 391 µW | 390 µW |
| 45 PVT corners: A0 / PM | 70.4–78.0 dB / ≥ 71.1° | 70.2–78.0 dB / ≥ 69.9° |

Layout 73.8 × 63.6 µm, magic DRC 0, netgen LVS "Circuits match uniquely".

The stages are the same as in the telescopic walkthrough without the CMFB-specific steps: gm/Id
characterization, sizing in `design.py`, channel-length optimization, generated xschem schematic,
pre-layout suite (`sims.py`, ~2 min), scripted layout, DRC/LVS, RC extraction and post-layout suite.
The main lesson recorded here: minimum-width supply routing caused a −2.3 mV systematic offset and
cost 30 dB of CMRR until supplies were routed first on wide rails with many parallel accesses.
Rerun commands: `skills/iic-osic-analog-flow/examples/fc_opamp/PROJECT_README.md`.
