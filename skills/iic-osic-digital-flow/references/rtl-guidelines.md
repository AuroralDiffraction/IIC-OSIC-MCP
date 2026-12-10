# RTL guidelines for Yosys + OpenROAD on sky130

| rule | reason |
|---|---|
| `` `default_nettype none `` at the top, `` `default_nettype wire `` at the end of each file | catches typos as errors instead of implicit 1-bit wires |
| **no `` `timescale `` in synthesizable files** | LibreLane's Verilator lint compiles your RTL with cell blackboxes that have none → one TIMESCALEMOD warning per cell (494 seen). Put the timescale in the testbench and use `iverilog -Wno-timescale` |
| one module per file, file name = module name | Verilator DECLFILENAME; easier VERILOG_FILES globs |
| async active-low reset on every state flop: `always @(posedge clk or negedge rst_n)` | sky130 has `dfrtp` (reset) and `dfstp` (set) flops; no X in GLS; LVS/STA treat reset as a normal data input with the generic SDC |
| memories as `reg [W-1:0] mem [0:D-1]` with a synchronous write and **no reset** | Yosys maps them to enable flops (`edfxtp`), 1 per bit; adding a reset makes them bigger |
| parameters for widths and depths; derive the rest with `localparam` | one RTL for several configurations; LibreLane passes no parameters by default, so set defaults that you want hardened |
| no latches (`always @*` assigns every output in every branch; give a default) | the flow has no latch timing model; Yosys `latch.rpt` must be empty |
| no `initial` blocks in RTL, no delays (`#`) | ignored in synthesis; RTL/GLS mismatch |
| registered outputs where the interface allows | removes I/O feed-through paths that the generic SDC budgets at only 60 % of the period (2 ns in + 2 ns out at 10 ns) |
| avoid long arithmetic between a register and itself in one cycle (compare with a computed value, wide adders feeding a counter reload) | the UART's `cnt >= div-1` compare was the critical path; a down-counter with a pre-registered `div-1` gained 1.1 ns at ss |
| two-flop synchronizers for asynchronous inputs (`rxd`), reset to the idle level | metastability; avoids a false start bit after reset |
| use `case` with `default`, encode FSM states with `localparam` | Yosys FSM extraction and clean lint |
| keep the clock as a single port named in `CLOCK_PORT`; no gated or generated clocks without an SDC | the generic SDC knows only one clock |

Size intuition for sky130_fd_sc_hd (after synthesis, area-optimized): enable flop ≈ 26 µm², reset flop
≈ 25 µm², 2-input gate ≈ 4–6 µm². The UART (2 × 16 × 8 FIFO bits plus ~130 control flops) synthesized to
1085 cells and 16 337 µm², 69 % sequential. The die at 40 % core utilization was 213 × 224 µm.
