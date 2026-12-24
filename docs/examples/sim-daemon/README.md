# Example: sizing an OTA with the simulation manager

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../assets/sim-daemon-dark.svg">
    <img src="../../assets/sim-daemon-light.svg" alt="Architecture of the simulation manager. Agents call it through docker exec and a connector, which finds or starts the manager. Its scheduler starts simulations while slots and memory last; its sizing search chooses the next sizes from the results. Every simulation is its own process and writes its result to disk, so results survive a stop of the manager, the container or the agent." width="100%">
  </picture>
</p>

A recorded session with the background simulation tools (`sim_*`, `study_*`). The circuit is a five-transistor OTA with a
1 pF load in ihp-sg13g2 ([`tb_ota.spice`](tb_ota.spice)). It is a demonstration of the tools, not a finished design: there is no
mismatch analysis and no layout. ngspice does the simulations, and the search uses pycma, SciPy and scikit-learn.

Machine: 28 logical CPUs, 26 slots (the default is CPUs - 2), container image 2026.11, server 3.2.0. Times differ on other
machines.

## Results

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../assets/sim-daemon-results-dark.svg">
    <img src="../../assets/sim-daemon-results-light.svg" alt="A recorded session. Left: 45 corners run in 26 slots within 2.8 seconds, 44 pass and 1 misses a spec. Right: a sizing search over 240 designs, 42 of which meet the specs in all 4 corners." width="100%">
  </picture>
</p>

## 1. Search for sizes

```
study_start(name="demo_ota", pdk="ihp-sg13g2", netlist="tb_ota.spice", seed=1,
  params={"ib": {"min": "5u", "max": "100u"},
          "w1": {"min": "2u", "max": "60u", "step": "0.01u"}, "l1": {"min": "0.13u", "max": "2u", "step": "0.01u"},
          "w3": {"min": "1u", "max": "40u", "step": "0.01u"}, "l3": {"min": "0.13u", "max": "2u", "step": "0.01u"},
          "w5": {"min": "2u", "max": "60u", "step": "0.01u"}},
  specs={"ac_gain_db": {"min": 22}, "ac_ugf": {"min": "50meg"}, "ac_pm": {"min": 60}, "sat_margin": {"min": 0.05}},
  objective={"minimize": "power"},
  corners={"tt": {},
           "ss_hot":  {"temp_c": 125, "lib": {"mos_tt": "mos_ss"}, "params": {"vdd": 1.08}},
           "ff_cold": {"temp_c": -40, "lib": {"mos_tt": "mos_ff"}, "params": {"vdd": 1.32}},
           "ff_hot":  {"temp_c": 125, "lib": {"mos_tt": "mos_ff"}, "params": {"vdd": 1.08}}},
  measure=[{"name": "ac", "kind": "ac", "signal": "v(out)"},
           {"name": "idd", "kind": "stats", "signal": "i(vdd)", "plot": "op"}],
  derive={"power": "-vdd*idd_avg/2"}, op_devices=["^x1\\."],
  start_points=[{"ib": "20u", "w1": "10u", "l1": "0.5u", "w3": "5u", "l3": "0.5u", "w5": "10u"}])
sim_wait(ids=["demo_ota"])
```

The call returns at once; `sim_wait` returned when the 240 designs were done, 21 s after the start. The deck holds two copies
of the OTA, so `power` divides the supply current by two. The answer:

```
best: point 209: ib=49.86u, w1=19.35u, l1=720n, w3=16.36u, l3=390n, w5=11.75u
metric        wanted  typical  worst corner
ac_gain_db     >= 22    24.56         22.03  ok
ac_ugf      >= 50meg   67.75M        50.19M  ok
ac_pm          >= 60    87.46         86.11  ok
sat_margin   >= 0.05   0.1971       0.05242  ok
power       minimize   119.1u        132.3u
```

The right-hand chart shows all designs ([`study.csv`](study.csv)). The search starts at random, then runs a Bayesian search and
CMA-ES side by side from two different starting points, then tunes the best design locally. Power rises on the way because
the low-power designs miss the specs.

## 2. Check the winner in 45 corners

`sim_submit` with the netlist `best/tt.spice` from the study's folder, and 5 process corners x 3 temperatures (-40, 27, 125 °C) x
3 supplies (1.08, 1.2, 1.32 V). It returned after 0.7 s with 26 runs started and 19 queued; all results were back 2.8 s after
the call ([`signoff.csv`](signoff.csv), left-hand chart). In this recording the agent had nothing else to do and waited.

44 corners passed. `fs_125_1.08` (fast NMOS, slow PMOS, hot, low supply) had a saturation margin of 12 mV instead of
50 mV. The search had not been given that corner.

## 3. Search again with that corner

A second study started from the winner with the fifth corner added. It did **not** find a solution: after 240 designs, and after
`study_update(name="demo_ota2", budget=600)`, the best design still had 21.7 dB of gain in the worst corner instead of 22 dB, with
bandwidth and headroom right at their limits. The study cannot prove that no solution exists, but this points to a trade-off
between gain, bandwidth and headroom in this simple circuit. The next step is a design decision: another topology, or a
different spec.
