# Simulation recipes (ngspice, batch)

Single-ended testbenches are in `scripts/kit/scripts/sims.py`; the fully differential suite
(`scripts/kit_fd/scripts/sims.py`) is described in `fully-differential.md`. All testbenches are in `sims.py` (`t_ac`, `t_rej`, `t_swing`, `t_icmr`, `t_tran`, `t_noise`,
`t_corner`, `t_mc`). They take the DUT subckt text from any netlist (`load_sub` un-comments the
xschem `**.subckt` lines) and run in parallel with `ProcessPoolExecutor(16)`. Each writes `<name>.log`
and `wrdata` files into the output folder, and `metrics.json` collects everything.

## Testbenches
| metric | setup | extraction |
|---|---|---|
| Open-loop AC | `Lfb out inn 1e9`, `Cfb inn 0 10`, `Vin inp cm dc 0 ac 1`, `CL out 0 2p`; DC loop closed, AC loop open | `meas ac a0 find vdb(out) at=10`; `gbw when vdb(out)=0 fall=1`; phase via `180/pi*cph(out)` (continuous); PM = 180 + phase at GBW |
| CMRR | same, AC on the CM source, `Cfb inn cm 10` so both inputs move | CMRR = Ad − Acm (dB at 10 Hz and vs f) |
| PSRR± | AC on Vdd (Vss), inputs quiet | PSRR = Ad − A_supply |
| Output swing | open loop, `Vd inp inn` swept ±20 mV in 20 µV steps around VCM | gain = dVout/dVd; range where gain ≥ A0/2 and ≥ 1000 V/V |
| Buffer input range | unity gain (`out` tied to `inn`), Vin 0 → 1.8 V | range with dVout/dVin ≥ 0.99 and abs(Vout − Vin) < 10 mV |
| Settling | buffer + CL, 100 mV step (1.05 → 1.15 V) | from `wrdata`: last excursion outside ±1 % / ±0.1 % of the step |
| Slew rate | buffer, 0.5 V step (0.95 → 1.45 V) | 10–90 % slope from the waveform (`meas … deriv … when` returned nothing). If the step is not fully slew-limited, use the 15–45 % slope instead (FD lesson) |
| Noise | open-loop setup, `noise v(out) Vin dec 20 1 1e9` | `setplot noise1` → `inoise_spectrum`; integrate 1 Hz–10 MHz in Python; white = min over 10 kHz–10 MHz; 1/f corner ≈ f·((S(f)/S_w)² − 1) at 1 kHz |
| PVT | `t_ac` per corner, VCM = VDD − 0.7 V | min/max of A0, GBW, PM, power |
| Mismatch MC | `tt_mm` library, `.option seed=n`, buffer OP | Vos = V(out) − V(inp), 200 runs |

Current-source direction: `Iref vdd ibias 10u` pushes 10 µA *into* `ibias` (current flows from n+ through
the source to n−). Supply current `-i(Vdd)` includes Iref.

## ngspice pitfalls hit in this flow
- `@device[param]` vectors in a DC sweep need an explicit `.save @m…[gm] …` line in the netlist.
  Otherwise `wrdata` repeats the final value at every point. Building the `.save` list inside `.control` with
  `foreach` and `$var` did not work; generate the lines in Python.
- `print a b c` with several vectors prints a table; print one vector per line to parse `name = value`.
- Internal nodes of the DUT are `v(xop.fa)`, not `v(fa)`.
- `wrdata file v1 v2` writes (x, y) column pairs per vector: data = `np.loadtxt(f)[:, 1::2]`.
- Parse `meas`/`print` output with `^\s*([a-z_0-9]+)\s*=\s*([-+0-9.eE]+)`.
- Each ngspice run takes 2–8 s (schematic). RC-extracted netlists (~900 lines, ~500 R) are 3–5× slower,
  so always run their suites through `run_job.sh`.
- Pre-layout AC with the xschem netlist exactly matched the Python-generated subckt. Do that comparison
  whenever both exist, as a check on netlisting.

## Design-loop helpers (design.py)
- `tb_op(sz, corner, temp, vdd, vcm)` → per-device dict (id vgs vds vdsat vth gm gds) and node voltages;
  `print_op` prints margins (Vds − Vdsat) and gm/gds.
- `tb_ac(sz, …)` → A0, GBW, PM, f3dB, VOUT.
- `scale(BASE, Lin=…, Lps=…)` scales W with L inside each group in `GROUPS`, keeping current density, so
  bias points barely move while ro rises.
- Optimization reading from the reference design: the upper output resistance gm5·ro5·(ro3‖ro1) limited
  gain. Doubling the PMOS-cascode L gave +3.3 dB, the PMOS sources +1.5 dB, the input pair and NMOS
  cascodes +1 dB each. Lengthening the NMOS mirror cost up to 16° of PM (mirror pole), and tail/bias L
  did nothing.
- After any sizing change, re-check margins at ss/125 °C and ff/−40 °C. A bias diode L that adds
  0.15 dB at tt can cost 9 dB at ss/125 °C.

## Lessons from the fully differential suite (apply to any testbench)
- **`alter` inside one ngspice run** replaces many runs: `alter @vd[acmag] = 0`, `alter @vcmi[acmag] = 1`,
  then `ac` again; `alter vd = 0.4` changes a DC value. Unroll loops in Python (`let a{k} = …`,
  `print a{k}`); a 200-run Monte Carlo then needs one process per seed with four AC analyses each.
- **Per-point AC beats a fine DC sweep** for gain-vs-output curves: a servoed DC sweep with very tight
  tolerances lost convergence partway and produced garbage silently.
- **Check a derived number against its raw data** (print a few sweep points) before reporting it.
- **Monte Carlo is slow with mismatch models**: about 13 runs/min with 16 workers on the schematic, a third
  of that while an RC suite runs in parallel. Budget 15 min (schematic) to 45 min (RC) for 200 runs.
- Middlebrook double injection gives exact loop gain at an internal node without a DC break:
  T = (Tv·Ti − 1)/(Tv + Ti + 2). `wrdata` of complex AC vectors writes (x, re, im) per vector.
