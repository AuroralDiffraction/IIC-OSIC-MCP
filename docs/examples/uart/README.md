# Example digital workflow: UART controller, RTL to GDS (sky130A, LibreLane)

This walkthrough shows a complete agentic digital flow run through the iic-osic-tools MCP server:
specification, RTL, self-checking verification, LibreLane RTL-to-GDS with multi-corner timing closure,
sign-off, gate-level simulation and an IEEE-style report, all executed by an AI agent inside the
IIC-OSIC-TOOLS container. The scripts are the **iic-osic-digital-flow** skill's kit
(`skills/iic-osic-digital-flow/scripts/kit`). The reference project is in
`skills/iic-osic-digital-flow/examples/uart/` (RTL, testbench, final config, iteration data, process
log), and the report the agent wrote is [`uart_report.pdf`](uart_report.pdf).

<p align="center">
  <img src="uart_layout.jpg" width="48%" alt="UART macro layout, 213 x 224 um, sky130A">
  <img src="uart_wave_tx.png" width="48%" alt="UART transmit waveform from the RTL simulation">
</p>

To run it yourself, install the server and skills (repository README), then ask your AI assistant,
for example:

> Using the iic-osic-tools and iic-osic-digital-flow skills (or the MCP server alone), design a UART
> controller with a 16-bit baud divisor, 16-deep TX/RX FIFOs, configurable parity and stop bits and a
> simple register bus. Verify it, harden it on sky130A at 100 MHz with LibreLane, close timing at all
> corners, and write an IEEE-style report.

## Design

| | |
|---|---|
| features | 16-bit baud divisor (16× oversampling), 16 × 8 TX/RX FIFOs, parity none/even/odd, 1/2 stop bits, sticky overrun/frame/parity errors (W1C), flush, loopback, maskable interrupt |
| RTL | `uart_top` (registers, bus, errors, irq), `uart_baudgen`, `uart_fifo` (first-word fall-through), `uart_tx`, `uart_rx` (2-FF synchronizer, start-bit validation, 3-sample majority vote) |
| bus | synchronous, 3-bit address, 16-bit data, `we`, `re`; register map in `examples/uart/PROJECT_README.md` |
| target | sky130A, `sky130_fd_sc_hd`, 100 MHz at all nine sign-off corners (ss/tt/ff × min/nom/max RC) |

## Stages and the MCP calls behind them

| # | stage | what the agent runs | output |
|---|---|---|---|
| 0 | connect | `environment`; `run_command "librelane --version; which yosys openroad iverilog verilator"` | tools, PDKs, existing projects |
| 1 | project | `new_project.sh <kit> /foss/designs/sky130_uart uart_top clk 10` (kit from the installer's `--deploy-kits`, or written with `write_file`) | tree, `env.sh`, `librelane/config.json` from the template |
| 2 | RTL | `write_file rtl/*.v` (Verilog-2005, `default_nettype none`, no `timescale`, async active-low reset) | 5 modules |
| 3 | verification | `sim_rtl.sh`: Verilator `--lint-only -Wall`, Icarus run of the self-checking testbench (T1–T10) | `RESULT: 152 checks, 0 errors`; receiver tolerance −4 % to +5 % |
| 4 | flow | `start_job` → `run_flow.sh run<N>` (LibreLane Classic, 78 steps, ~3 min) | `librelane/runs/run<N>/final/` |
| 5 | diagnosis | `metrics.py`, `diag_timing.py` (worst path mapped to RTL registers, slew drivers, fanout), `collect_runs.py` | per-corner tables, iteration table |
| 6 | closure | one config or RTL change per run (table below) | run 7: clean at 9 corners |
| 7 | sign-off | DRC (Magic + KLayout), LVS, XOR, antenna from `metrics.json`; `sim_gls.sh run7 nl` on the post-route netlist | all 0; GLS 152/152 |
| 8 | look at it | `render_layout.py` (KLayout batch), `plot_wave.py` (VCD), `view_image` | layout and waveform above |
| 9 | report | `report_data.py run7` → `assets/report_template` (`plots.py`, `gen_tex.py` asserts every claim, `pdflatex`) | IEEE PDF |

## How timing closed

Every run was clean on DRC, LVS, XOR and antenna; the iterations were about timing and electrical
rules (worst of nine corners, from `examples/uart/iterations.json` and `PROCESS_LOG.md`):

| run | change | setup WNS | slew / fanout violations | diagnosis |
|---|---|---|---|---|
| 1 | template defaults, 10 ns, 40 % utilization | −0.537 ns | 555 / 45 | 1.37 ns of the critical path in one `clkdlybuf4s50_1` used as a fanout buffer |
| 2 | `PNR_CORNERS` tt/ss/ff, post-GRT repair | −0.537 ns | 555 / 45 | no change: the resizer already used all corners |
| 3 | exclude delay cells (`clkdlybuf4s*`, `dlygate*`, `dlymetal*`) | +0.089 ns | 375 / 43 | heuristic antenna diodes added after repair (450) load the nets |
| 4 | heuristic diode insertion off, slew margins, CTS clustering | +0.091 ns | 54 / 0 | residual slews at max-RC slow corners (estimate vs RCX) |
| 5 | repair at `max_ss` / `min_ff`, larger slew margin | +0.090 ns | 13 / 0 | weakest drivers left |
| 6 | also exclude `buf_1`, `clkbuf_1`, `*_0` | +0.028 ns | 0 / 0 | new critical path: `DIV-1` subtract and compare in the baud generator |
| 7 | **RTL fix**: baud generator as a down-counter reloading a registered `DIV-1` | **+1.149 ns** | 0 / 0 | final; worst path is now the bus read path |

The last step is the lesson of the example: once the flow settings were right, the remaining critical
path was the design's own logic, and a small RTL change bought 40 times more slack than any knob.

## Final results (run 7)

| | |
|---|---|
| macro | 213.1 × 223.9 µm, 2140 cells (401 flip-flops), 51.2 % utilization |
| timing | 100 MHz at 9 corners: setup WNS +1.149 ns (max_ss_100C_1v60), hold +0.111 ns (min_ff_n40C_1v95), reg-to-reg slack ≥ 1.83 ns |
| electrical | 0 max-slew / max-cap / max-fanout violations; 24 antenna diodes; IR drop 0.75 mV |
| sign-off | Magic and KLayout DRC 0, LVS "Circuits match uniquely", XOR 0, antenna 0 |
| power | 4.89 mW at nom_tt (default switching activity, an upper estimate) |
| verification | 152/152 checks on RTL and on the post-route gate-level netlist |
| flow | LibreLane 3.1.0.dev6, about 3 min per run (78 steps) |

Rerun commands: `skills/iic-osic-digital-flow/examples/uart/PROJECT_README.md`.

## Adapting the flow

- **Another block:** new RTL and testbench in the project tree, `CLOCK_PERIOD` and utilization in
  `librelane/config.json`; keep the template's cell exclusions and repair settings as the starting point.
- **Another PDK:** change `--pdk`/`--scl` in `run_flow.sh`, the excluded cell names, and the cell
  models in `sim_gls.sh` (`skills/iic-osic-tools/references/pdks.md` and `digital-flow.md`).
- **Mixed-signal:** harden an analog macro first (see the analog examples) and add it under `MACROS`
  (`skills/iic-osic-tools/references/digital-flow.md`, section 6).
