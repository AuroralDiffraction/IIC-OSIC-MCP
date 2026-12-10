# Process log: UART controller, RTL → GDS in IIC-OSIC-TOOLS (sky130A)

Date: 2026-12-10. All work ran inside the `iic-osic-tools_xserver` container through the
iic-osic-tools MCP server (`run_command`, `launch_gui`, `write_file`, `screenshot`). Files were
written straight into `/foss/designs/sky130_uart`, which is the same folder as Windows
`%USERPROFILE%\eda\designs\sky130_uart`. Long jobs ran detached through `scripts/run_job.sh`,
with logs in `logs/`.

## 0. Environment check
| item | value |
|---|---|
| container | Ubuntu 24.04, 28 cores, default PDK `ihp-sg13g2` (overridden with `--pdk sky130A`) |
| PDKs | sky130A, gf180mcuD, ihp-sg13g2, asap7, ... in `/foss/pdks` (`PDK_ROOT=/foss/pdks`) |
| flow | LibreLane 3.1.0.dev6 (Classic flow), `--manual-pdk --pdk-root /foss/pdks` |
| tools | Yosys 0.71, OpenROAD 26Q4-2518, Magic 8.3.706, KLayout 0.30.14, Netgen 1.5.332, Icarus Verilog 14.0 (devel), Verilator 5.054 |

## 1. Specification (fixed before the design)
- 8-bit UART with 8 data bits, optional even/odd parity, 1 or 2 stop bits.
- Baud rate set at runtime: a 16-bit divisor, 16× oversampling, `baud = f_clk / (16·DIV)`.
- TX and RX FIFOs, depth set by a parameter (`FIFO_AW = 4`, so 16 × 8).
- Status flags (empty, full, busy, levels), sticky overrun/frame/parity errors (W1C), flush,
  internal loopback, maskable interrupt.
- Simple synchronous register bus (3-bit address, 16-bit data, `we`, `re`).
- Implementation target: sky130A, `sky130_fd_sc_hd`, 100 MHz at all nine sign-off corners
  (ss/tt/ff × min/nom/max RC).

## 2. RTL (`rtl/`)
| file | content |
|---|---|
| `uart_top.v` | register file, bus decode and read mux, error flags, interrupt, loopback |
| `uart_baudgen.v` | 16× tick generator (final: down-counter with registered `DIV-1`) |
| `uart_fifo.v` | synchronous first-word-fall-through FIFO with occupancy counter |
| `uart_tx.v` | TX FSM (IDLE/START/DATA/PAR/STOP), pops the FIFO |
| `uart_rx.v` | 2-FF synchronizer, start-bit validation, 3-sample majority vote, frame/parity check |

## 3. Verification
- `scripts/sim_rtl.sh`: Verilator `--lint-only -Wall`, then Icarus simulation of `tb/tb_uart.v`.
- Tests T1–T10 (reset values, TX FIFO full and drop, RX overrun, 8E2, 8O1 at DIV=1, error
  injection, glitch rejection, loopback and irq, runtime baud change, baud tolerance).
- First run: 150/150 checks passed. T10 (tolerance) was added later; the final run has 152/152.
- Receiver tolerance (8 back-to-back frames): all intact from −4 % to +5 % sender rate error.
- `scripts/sim_gls.sh run7`: the same testbench on the post-route netlist with the sky130 functional
  cell models (`-DFUNCTIONAL -DUNIT_DELAY=#1`): 152/152, identical tolerance sweep.
- Issue: adding `` `timescale `` to the RTL produced 494 `TIMESCALEMOD` warnings in LibreLane's
  Verilator lint step (its cell blackboxes have no timescale). Fix: no timescale in the RTL;
  `-Wno-timescale` in the Icarus scripts.

## 4. Flow iterations (`librelane/config.json`, `scripts/run_flow.sh`)
Each run took about 3 minutes (78 steps). Every run was clean on DRC (Magic and KLayout), LVS,
XOR and antenna checks; the iterations were all about timing and electrical rules.

| run | time | change | result (worst of 9 corners) | diagnosis |
|---|---|---|---|---|
| 1 | 00:50–00:53 | initial config: 10 ns, 40 % util, defaults | WNS −0.537 ns, TNS −1.36, 555 slew, 45 fanout | critical path rx FIFO `rptr` → 16:1 mux → `rdata`, 1.37 ns in one `clkdlybuf4s50_1` fanout buffer; slew violations = delay cells driving high-fanout nets (`rx_byte` → 16 FIFO entries) |
| 2 | 00:54–00:57 | `PNR_CORNERS` tt/ss/ff, `RUN_POST_GRT_DESIGN_REPAIR`, `RUN_POST_GRT_RESIZER_TIMING` | identical to run 1 | resizer steps already used all corners (`RSZ_CORNERS` falls back to `STA_CORNERS`); the problem is the cell choice |
| 3 | 00:58–01:01 | `EXTRA_EXCLUDED_CELLS` = `clkdlybuf4s*`, `dlygate*`, `dlymetal*` | WNS +0.089, 375 slew, 43 fanout | heuristic diode insertion runs after repair and put 450 diodes on sink pins: fanout 21 vs limit 10 |
| 4 | 01:02–01:04 | `RUN_HEURISTIC_DIODE_INSERTION=false`, slew margin 30/25 %, `CTS_SINK_CLUSTERING_SIZE=10` | WNS +0.091, 54 slew, 0 fanout | remaining slews 0.796 vs 0.75 ns at max-RC slow corners: estimate-vs-RCX residue |
| 5 | 01:05–01:08 | `PNR_CORNERS` = nom_tt, max_ss, min_ff; slew margin 35/30 % | WNS +0.090, 13 slew | weakest drivers (`buf_1`, `_0` cells) left |
| 6 | 01:08–01:11 | also exclude `buf_1`, `clkbuf_1`, `*_0`; GRT slew margin 40 % | WNS +0.028, **0 violations** | new critical path: `div` → `DIV-1` subtract → `>=` compare → baud counter |
| 7 | 01:13–01:16 | **RTL**: baud generator as down-counter, reload from registered `DIV-1` | **WNS +1.149 ns**, 0 violations | final; critical path is now the bus read path (rx `rptr` → `rdata`), reg-to-reg slack ≥ 1.83 ns |

## 5. Sign-off (run 7)
- Die 213.1 × 223.9 µm, 2140 cells (401 flip-flops), 51.2 % utilization.
- Setup worst +1.149 ns (max_ss_100C_1v60), hold worst +0.111 ns (min_ff_n40C_1v95). 0 setup, hold,
  slew, cap and fanout violations at all nine corners. 154 hold buffers inserted after CTS.
- Magic DRC 0, KLayout DRC 0, Netgen LVS "Circuits match uniquely", XOR 0, antenna 0.
- IR drop 0.75 mV. Power 4.89 mW at nom_tt with default activity (an upper estimate).
- Outputs: `librelane/runs/run7/final/{gds,lef,lib,def,nl,pnl,spef,sdf,...}`.

## 6. Report (`report/`)
- `scripts/report_data.py run7` (container) → `report/data/bundle.json`.
- `report/plots.py`, `report/gen_tex.py` (Windows Python + TeX Live 2024) → `report/main.tex` →
  `main.pdf`. `gen_tex.py` asserts every claim in the prose against the data. While writing the
  report it caught a draft sentence saying "no hold buffers were needed"; the resizer log shows 154.
- Figures: KLayout render (`scripts/render_layout.py`), TX waveform from the VCD
  (`scripts/plot_wave.py`), and corner, iteration, tolerance and power plots.

## 7. Pitfalls met (also recorded in the skill)
1. `clkdlybuf4s*`/`dlygate*` used as repair buffers: slow-corner setup and slew failures. Exclude them.
2. `PNR_CORNERS` does not change the resizer steps, which already use `STA_CORNERS`.
3. Heuristic antenna diodes run after repair and add pin load. Turn them off when GRT reports no
   antenna violations.
4. The resizer's estimated parasitics are more optimistic than RCX at max-RC slow corners: repair at
   `max_ss`, keep a slew margin, exclude `_0`/`_1` drivers.
5. LibreLane's Verilator lint step flags a `` `timescale `` in user RTL (TIMESCALEMOD).
6. Writing a script through a bash heredoc turned `\a` in a LaTeX string into a BEL character.
   Write patch scripts as files with raw strings.
7. The flow returns rc=2 when the checker steps fail (timing/slew), but it still writes `final/`.
   Read `metrics.json`, not only the return code.
