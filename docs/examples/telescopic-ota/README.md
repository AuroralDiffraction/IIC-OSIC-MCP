# Example analog workflow: telescopic-cascode fully differential OTA (sky130A)

This walkthrough shows a complete agentic analog flow run through the iic-osic-tools MCP server:
specifications to an RC-extracted, DRC/LVS-clean layout and an IEEE-style report, all executed by
an AI agent inside the IIC-OSIC-TOOLS container. The scripts are the **iic-osic-analog-flow** skill's
fully differential kit (`skills/iic-osic-analog-flow/scripts/kit` + `kit_fd`). The reference result
is in `skills/iic-osic-analog-flow/examples/tele_ota/`, and the report the agent wrote is
[`tele_ota_report.pdf`](tele_ota_report.pdf).

To run it yourself, install the server and both skills (repository README), then ask your AI
assistant, for example:

> Using the iic-osic-tools and iic-osic-analog-flow skills (or the MCP server alone), design a fully differential
> telescopic-cascode OTA with CMFB in sky130A: 1.8 V, 2 pF per output, 10 µA reference, A0 > 80 dB,
> GBW > 80 MHz, PM > 60°. Take it to post-layout and write an IEEE-style report.

The agent asks about anything that is genuinely open (single-ended vs fully differential, scope, report
format), then works through the stages below. Expect a few hours in total, mostly unattended
simulation jobs.

## Circuit

27 devices, pins `vdd vss inp inn outp outn vocm ibias` (vod = outp − outn = +A·(inp − inn)).

| block | devices | role |
|---|---|---|
| input pair + tail | M1, M2, M0 | NMOS pair, 140 µA tail |
| NMOS cascodes | M3, M4 (gate `vbnc`) | telescopic cascode |
| PMOS cascodes | M5, M6 (gate `vbpc`) | |
| PMOS loads, split | M7A/M8A (fixed, `vbp`), M7B/M8B (CMFB-controlled, `vcmfb`) | half of the load current is under CMFB control |
| CMFB | MC1–MC4 (LVT sense pairs), MC0A/B (tails), MCD1/2 (diode loads) | two-pair CMFB comparing outp/outn with `vocm` |
| bias | MB1–MB8 | mirrors and cascode-bias diodes; `vbnc` from two stacked diodes MB7 + MB8 |

## Stages and the MCP calls behind them

Every command runs in the container through `run_command`; anything longer than about 2 minutes
goes through `start_job` (or the kit's `run_job.sh` launched detached) and is polled.

| # | stage | what the agent runs | output |
|---|---|---|---|
| 0 | connect | `environment`; `run_command "source …/env.sh; which xschem ngspice magic netgen"` | container, PDKs, existing projects |
| 1 | project | `new_project.sh <kit_fd> /foss/designs/sky130_tele_ota tele_ota` (kit deployed by the installer's `--deploy-kits`, or written with `write_file`) | project tree with `env.sh` (sky130A) |
| 2 | device data | `python3 char.py`; `python3 gmid_lookup.py size n 1 16 70` … | gm/Id, gm/gds, fT tables vs L |
| 3 | first sizing | edit `TOPO`/`BASE` in `design.py`; `python3 design.py op`, `ac`, `cm`, `corners` | OP table with Vds−Vdsat margins, A0/GBW/PM, CMFB loop gain, 7-corner check |
| 4 | bias tuning | `tune_bias.py`, `tune_vbnc.py` (corner sweeps, as jobs) | cascode-bias diode sizes that hold at ss/125 °C/1.62 V |
| 5 | optimization | `optimize.py sens`, then `optimize.py comb` as a job; `variants.py` | gain vs area knee under PM, GBW and CMFB-PM limits |
| 6 | schematic | `make_xschem.py`; `xschem -q -x -n -s` netlist; device count and per-device compare vs `design.py` | `tele_ota.sch/.sym`, testbench, SPICE netlist |
| 7 | pre-layout characterization | job: `sims.py <netlist> $PROJ/sim/pre` (~15 min) | servoed AC, CMFB response, CMRR/PSRR, swing, ICMR, transients, noise, 45 PVT corners, 200-run Monte Carlo → `metrics.json` |
| 8 | layout | `build_layout.py gen`; job: `layout_flow.sh` (build → magic DRC → extract → netgen LVS → GDS → PEX) | `DRC_TOTAL 0`, "Circuits match uniquely", GDS, C-only and RC netlists |
| 9 | post-layout | job: `sims.py <rcx netlist> $PROJ/sim/post` (~40–60 min); `diag_rpwr.py`, `diag_ir.py` | post-layout metrics; supply IR diagnosis |
| 10 | look at it | `klayout -z -r render_layout.py`, then `view_image` (server 2.0) | layout PNG |
| 11 | report | `report_data.py`, `export_bundle.py` → data to the agent's side → `report_template_fd` (`plots.py`, `gen_tex.py`, LaTeX) with a number cross-check | IEEE two-column PDF, project README |

## How the design converged

Recorded in `examples/tele_ota/iterations.json` (tt/27 °C/1.8 V schematic; A0 at ss/125 °C/1.62 V in
the last column):

| step | A0 | GBW | PM | CMFB PM | A0 (ss, 125 °C, 1.62 V) |
|---|---|---|---|---|---|
| first cut from gm/Id, 120 µA tail | 76.1 dB | 72.6 MHz | 81.4° | – | – |
| headroom re-allocation (LVT CMFB pair, bias unit at gm/Id 16, VOCM = VDD/2 + 0.1 V) | 77.3 dB | 75.0 MHz | 81.6° | 78.9° | – |
| Vbpc diode MB5: L 1.0 → 1.3 µm | 78.6 dB | 75.0 MHz | 81.6° | 78.9° | 70.8 dB |
| PMOS cascodes L 0.5 → 1 µm | 80.7 dB | 74.5 MHz | 81.7° | 77.6° | 72.7 dB |
| tail 140 µA, L(M5,6) 1.25 µm, L(M7A,8A) 1.5 µm | 82.0 dB | 86.4 MHz | 80.5° | 76.3° | 73.4 dB |
| stacked Vbnc diodes MB7 + MB8 (final) | 82.8 dB | 87.0 MHz | 80.7° | 76.3° | 75.2 dB |

The last step is a typical lesson of the flow: a single strongly inverted Vbnc diode looked fine at tt
but left M3 only 0.107 V above Vdsat at the slow/hot/low-supply corner (gm/gds 43); two stacked
moderate-inversion diodes track the cascode VGS and raised worst-corner A0 by 1.8 dB (M3 gm/gds 73).

Post-layout, the output common-mode error grew from 5.9 mV (C-only) to 14.6 mV (RC). Shorting the VSS
routing resistance in the extracted netlist brought it back to 5.2 mV (`diag.json`): IR drop under
the wide tail. Widening the supply accesses (`MAX_SUPPLY_EXTRA` 2 → 6; VSS accesses 38 → 52) reduced
it to 11.3 mV in the final layout.

## Final results (tt, 27 °C)

| | schematic | RC-extracted |
|---|---|---|
| A0 | 82.8 dB | 82.9 dB |
| GBW (CL = 2 pF per output) | 87.0 MHz | 84.9 MHz |
| phase margin | 80.7° | 80.2° |
| power | 342 µW | 338 µW |
| CMFB loop T0 / f_u / PM | 73.8 dB / 7.76 MHz / 76.3° | |
| slew rate (differential) | 49.3 V/µs | 47.9 V/µs |
| 0.1 % settling (0.1 V step) | 37.5 ns | 38.6 ns |
| input-referred noise (white) | 9.23 nV/√Hz | 9.29 nV/√Hz |
| offset σ (200-run MC) | 1.16 mV | 1.18 mV |
| CMRR median (MC) | 76.3 dB | 75.4 dB |
| 45 PVT corners: A0 / GBW / PM | 72.8–86.3 dB / 69.6–102.7 MHz / ≥ 80.5° | 72.9–86.4 dB / 68.1–100.1 MHz / ≥ 80.0° |

Layout 82.5 × 80.9 µm, 93 fingers, magic DRC 0, netgen LVS match. Open issues stated in the report:
narrow input CM range (0.84–1.02 V, inherent to a telescopic stage at 1.8 V), A0 < 80 dB in 17 of
45 corners, output-CM accuracy under mismatch limited by the CMFB transconductance, and
mirror-symmetric rather than common-centroid matching. Full table and rerun commands:
`skills/iic-osic-analog-flow/examples/tele_ota/PROJECT_README.md`.

## Adapting the flow

- **Another topology:** edit `TOPO`, `PINS`, `BASE` and `GROUPS` in `design.py`, the `PLACE` dict in
  `make_xschem.py`, and the row lists in `build_layout.py`. `sims.py` works for any circuit with the
  same pinout (single-ended kit: `vdd vss inp inn out ibias`).
- **Another PDK:** replace model includes, device names and the magic gencell calls (see
  `skills/iic-osic-tools/references/pdks.md`), and re-run `char.py` for new gm/Id tables. For IHP,
  sign off DRC/LVS with the KLayout decks.
- **The folded-cascode op amp** (`examples/fc_opamp/`) is the single-ended counterpart, built with
  `scripts/kit` alone.
