# sky130_uart: UART controller with configurable baud rate and FIFOs (sky130A, LibreLane)

RTL → GDS in the IIC-OSIC-TOOLS container. Final run: `librelane/runs/run7`.
Report: `report/main.pdf`. Process log: `PROCESS_LOG.md`.

| | |
|---|---|
| features | 16-bit baud divisor (16× oversampling), 16×8 TX/RX FIFOs, parity none/even/odd, 1/2 stop bits, sticky errors, loopback, irq |
| macro | 213.1 × 223.9 µm, 2140 cells, 401 flip-flops, 51.2 % utilization |
| timing | 100 MHz at 9 corners; setup WNS +1.149 ns (max_ss), hold +0.111 ns (min_ff); no slew/cap/fanout violations |
| sign-off | Magic and KLayout DRC 0, LVS match, XOR 0, antenna 0 |
| power | 4.89 mW at nom_tt (default switching activity) |
| verification | 152/152 checks on RTL and on the post-route gate-level netlist |

## Register map
| addr | name | access | bits |
|---|---|---|---|
| 0 | DATA | W push TX / R RX head (pop with `re`) | [7:0] |
| 1 | STATUS | R, W1C [7:5] | 0 tx_empty, 1 tx_full, 2 rx_empty, 3 rx_full, 4 tx_busy, 5 overrun, 6 frame_err, 7 parity_err, [12:8] rx_count |
| 2 | CTRL | RW | 0 tx_en, 1 rx_en, 2 parity_en, 3 parity_odd, 4 stop2, 5 loopback, 6 irq_rx_en, 7 irq_tx_en, 8 tx_flush, 9 rx_flush |
| 3 | BAUD | RW | divisor (reset 27 = 115 200 baud at 50 MHz; use 54 at 100 MHz) |
| 4 | LEVEL | R | [4:0] tx_count, [12:8] rx_count |

## Rerun (inside the container)
```bash
cd /foss/designs/sky130_uart
bash scripts/sim_rtl.sh                       # lint + RTL simulation (~2 s)
# full flow (~3 min), detached, log in logs/flow_run7.log:
bash scripts/run_job.sh flow_run7 bash scripts/run_flow.sh run7
python3 scripts/metrics.py librelane/runs/run7   # sign-off summary
bash scripts/sim_gls.sh run7 nl > logs/sim_gls_run7.log   # gate-level simulation (~10 s)
python3 scripts/collect_runs.py                  # table of all runs
klayout -z -rd gds=librelane/runs/run7/final/gds/uart_top.gds -rd out=report/img/uart_top -r scripts/render_layout.py
python3 scripts/plot_wave.py sim/tb_uart.vcd report/img/wave_tx.png
python3 scripts/report_data.py run7              # -> report/data/bundle.json
```
Report (Windows, TeX Live): `cd report; python plots.py; python gen_tex.py; pdflatex main; pdflatex main`.

Open the layout: `klayout librelane/runs/run7/final/gds/uart_top.gds` or
`librelane --manual-pdk --pdk-root /foss/pdks --pdk sky130A --last-run --flow openinklayout librelane/config.json`.

## Layout
| path | content |
|---|---|
| `rtl/` | uart_top, uart_baudgen, uart_fifo, uart_tx, uart_rx |
| `tb/tb_uart.v` | self-checking testbench with serial line model (T1–T10) |
| `librelane/config.json` | final flow configuration |
| `librelane/runs/run1..7` | all flow iterations (about 375 MB each; delete run1–6 to save space) |
| `scripts/` | run_job, sim_rtl, sim_gls, run_flow, metrics, collect_runs, render_layout, plot_wave, report_data |
| `report/` | IEEE report: main_template.tex, gen_tex.py, plots.py, data/bundle.json, figs/, img/, main.pdf |
| `logs/` | simulation and flow logs |

## Open points
- `rdata` is combinational from `addr`. Registering it would remove the limiting I/O path.
- Power uses default activity. Run with a VCD/SAIF for a realistic number.
- GLS is unit-delay. Timing sign-off is multi-corner STA on RCX parasitics, not SDF simulation.
