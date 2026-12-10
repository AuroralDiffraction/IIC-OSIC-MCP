# Timing and electrical-rule closure with LibreLane on sky130

## Method
1. Run `diag_timing.py runs/<tag>`. It answers the four questions that decide the next move:
   - Which corner fails, and are reg-to-reg paths fine (then it is an I/O constraint issue)?
   - What is the worst path in RTL terms (flop instances are mapped to their `Q` net = register name)?
   - Which stage dominates (a single slow cell is a cell-choice problem; many even stages are logic depth)?
   - Which cell types drive the slew violators, and do fanout violators have diode pins on their nets?
2. Change **one** thing per run, with a new `--run-tag`, and note the hypothesis.
3. Confirm the effect with `collect_runs.py`. Results are deterministic: an identical WNS to the last
   digit means the change had no effect, which is itself a finding (run 2 below).

## Knob order (cheapest and most specific first)
| symptom (from diag_timing) | cause | fix |
|---|---|---|
| a `clkdlybuf4s*`/`dlygate*`/`dlymetal*` stage of 0.6–1.4 ns inside a setup path; slew violators driven by them | resizer picked delay cells as fanout buffers (weak drive, huge slew at ss) | `EXTRA_EXCLUDED_CELLS` += `sky130_fd_sc_hd__clkdlybuf4s*`, `dlygate*`, `dlymetal*` |
| fanout violations; violating nets list `ANTENNA__*` pins | heuristic diode insertion (after repair) added a diode per sink | `RUN_HEURISTIC_DIODE_INSERTION: false` if GRT antenna check is clean; keep `DIODE_ON_PORTS: in`, `GRT_ANTENNA_REPAIR_ITERS` |
| clock-leaf buffers with fanout > limit | CTS clusters bigger than `MAX_FANOUT_CONSTRAINT` | `CTS_SINK_CLUSTERING_SIZE` ≤ limit |
| slews 5–10 % over 0.75 ns only at `max_ss` (and some at `nom_ss`) | estimated parasitics optimistic vs RCX | `PNR_CORNERS` with `max_ss_100C_1v60`, `DESIGN_REPAIR_MAX_SLEW_PCT` 35, `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` 40 |
| remaining slews driven by `buf_1`, `clkbuf_1`, `*_0` cells | weakest drivers on long nets | exclude `sky130_fd_sc_hd__buf_1`, `clkbuf_1`, `*_0` |
| worst path is a long carry/compare chain between your own registers | RTL structure | restructure: precompute, register, count down to zero, one-hot |
| worst path starts or ends at a port | I/O budget (`IO_DELAY_CONSTRAINT`) plus combinational feed-through | register the output/input, or write a real SDC |
| hold violations after CTS | short paths + clock insertion delay; resizer fixes them post-CTS | normally automatic (`Inserted N hold buffers`); with delay cells excluded it uses ordinary buffers |

Things that did **not** help, and why:
- `PNR_CORNERS` alone: the resizer timing steps already use `RSZ_CORNERS or STA_CORNERS` (all nine).
  `PNR_CORNERS` only affects the estimates of placement, CTS and GRT steps.
- Raising margins while delay cells were allowed: the resizer kept choosing them.

## Reference: UART iteration history (100 MHz, worst of nine corners)
| run | cells | WNS (ns) | TNS | slew | fanout | diodes | change |
|---|---|---|---|---|---|---|---|
| 1 | 2437 | −0.537 | −1.36 | 555 | 45 | 487 | initial (defaults + heuristic diodes) |
| 2 | 2437 | −0.537 | −1.36 | 555 | 45 | 487 | `PNR_CORNERS` tt/ss/ff + post-GRT repair/resizer → no change |
| 3 | 2448 | +0.089 | 0 | 375 | 43 | 450 | exclude delay cells |
| 4 | 2044 | +0.091 | 0 | 54 | 0 | 24 | heuristic diodes off, slew margin 30/25 %, CTS cluster 10 |
| 5 | 2074 | +0.090 | 0 | 13 | 0 | 25 | repair at max_ss/min_ff, margin 35/30 % |
| 6 | 2047 | +0.028 | 0 | 0 | 0 | 24 | exclude `buf_1`, `clkbuf_1`, `*_0`; GRT margin 40 % |
| 7 | 2140 | +1.149 | 0 | 0 | 0 | 24 | RTL: baud generator down-counter with registered DIV−1 |

Evidence per step:
- Run 1 worst path `u_rxf.rptr[0]` → `mux4_2` → … → `rdata[7]`; stage `fanout139 clkdlybuf4s50_1` 1.366 ns.
  276 of 334 slew pins at max_ss were driven by `clkdlybuf4s50_1`.
- Run 3: 149 slew pins driven by `buf_1`, 23 by `clkbuf_1`; fanout 21 on buffers whose nets also held
  diode pins; worst path `div[2]` → four `or4` stages (≈1.0–1.5 ns each) → `u_baud.cnt[0]`.
- Run 4: slews 0.796 ns vs 0.75 at max_ss on FIFO-entry D pins.
- Run 7: worst path `u_rxf.rptr[0]` → 16:1 read mux → `rdata[5]` (I/O, +1.149 ns); reg-to-reg ≥ 1.83 ns;
  hold worst `u_baud.cnt[4]` → itself (+0.111 ns at min_ff); 154 hold buffers inserted post-CTS.

## Estimating fmax
`f ≈ 1 / (T − WNS_r2r)` from the reg-to-reg slack at a corner. It is approximate: the I/O delays (a % of
the period) and the clock uncertainty do not scale. For a real number, sweep `CLOCK_PERIOD` in separate
runs.

## Typical sky130_fd_sc_hd numbers (ss_100C_1v60, max RC)
`dfrtp_1` clk→Q ≈ 0.9–1.0 ns; `mux4_2` ≈ 1.4 ns; `or4_1` ≈ 1.3–1.5 ns; `buf_2` with fanout 10 ≈ 0.8 ns;
`clkdlybuf4s50_1` with fanout 11 ≈ 1.37 ns. At tt the same paths are roughly 2.5× faster.
A 16:1 flop-based FIFO read plus a register read mux to an output port with 2 ns output delay fits 10 ns
at ss with about 1 ns to spare.
