# Verification in the open flow

## Tools (container)
- Verilator 5.x: `verilator --lint-only -Wall -Wno-DECLFILENAME --top-module <top> rtl/*.v`. Treat every
  warning as a bug or waive it locally with `/* verilator lint_off <ID> */ … lint_on`.
- Icarus Verilog 14 (devel): `iverilog -g2012 -Wall -Wno-timescale -o tb.vvp tb.v rtl/*.v && vvp -n tb.vvp`.
  `-Wno-timescale` is needed because the RTL carries no `` `timescale `` (see rtl-guidelines.md); the
  testbench sets one and the RTL modules inherit it.
- Also present: cocotb 2.1 (Python testbenches), Verilator C++ simulation, GHDL and NVC (VHDL),
  GTKWave and Surfer (waveform GUIs).

## Testbench structure that worked (examples/uart/tb_uart.v)
- Clock and reset generation; drive bus inputs on `negedge clk` and sample on the next negedge,
  so RTL and GLS see clean setup and hold without races.
- Bus tasks `bus_write(addr, data)` and `bus_read(addr, pop, data)`.
- `check(name, got, exp)` increments `checks` and `errors` and prints `FAIL …` with the time.
- A **behavioural model of the far end** (here: a UART line). A driver task creates frames with error
  injection (bad parity, bad stop); a monitor `always` block decodes every frame on the output and checks
  start, data, parity and stop bits against an **expected queue** filled by the stimulus.
- A test list T1…Tn, each printing a header (`$display("T3 …")`), which `report_data.py` collects.
- Last lines: `RESULT: <n> checks, <m> errors[, extra]` and `TEST PASSED` / `TEST FAILED`; a global
  timeout `initial begin #(…); $display("TIMEOUT"); $finish; end`.
- `` `ifndef NO_VCD $dumpfile/$dumpvars `endif ``: GLS defines `NO_VCD` and runs much faster.

Coverage checklist for a peripheral: reset values of every register; every config bit; FIFO full, empty,
drop on full, overrun; error injection and sticky-flag clear (W1C); interrupt set and clear; on-the-fly
reconfiguration; maximum and minimum rates; a physical tolerance sweep (baud mismatch: the UART received
8/8 frames from −4 % to +5 %, consistent with ±4.3 % theory for mid-bit sampling).

## Gate-level simulation (`sim_gls.sh`)
```bash
iverilog -g2012 -Wno-timescale -Wno-implicit-dimensions -DFUNCTIONAL -DUNIT_DELAY=#1 -DNO_VCD \
  $PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/verilog/primitives.v \
  $PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v \
  runs/<tag>/final/nl/<top>.nl.v tb/tb.v
```
- Use the unpowered netlist `final/nl/`. The powered `final/pnl/` needs `-DUSE_POWER_PINS` and a testbench
  that drives VPWR/VGND/VPB/VNB.
- The netlist contains fill, tap, decap and diode cells; their models are empty and harmless.
- ~5 k cells × 5 ms of simulated time took 7 s, versus 1.4 s for RTL.
- GLS mismatches usually mean: a flop without reset (X), an `initial` value relied on in RTL,
  a testbench race, or `casez`/`x` semantics differing after synthesis.
- This is functional (unit-delay) simulation. Timing comes from STA. SDF annotation
  (`final/sdf/<corner>/…sdf`) needs `$sdf_annotate` and timing-check-capable models; Icarus support is
  limited, so prefer STA plus functional GLS.

## Waveforms
`plot_vcd.py <vcd> <png> <t0_ns> <t1_ns> <hier.sig>=<label> …` draws publication-quality timing diagrams
(the UART report figure came from a dedicated variant, `examples/uart/plot_wave.py`, that also annotates
bit fields). Interactive: `launch_gui "gtkwave $PROJ/sim/tb.vcd"` and `screenshot`.
