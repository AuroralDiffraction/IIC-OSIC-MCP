---
name: iic-osic-sim-daemon
description: "Run many circuit simulations in the background and size circuits automatically with the simulation manager of the iic-osic-tools MCP server (sim_submit, sim_wait, sim_status, sim_results, sim_stop, study_start, study_status, study_update). Runs ngspice, Xyce or any command in parallel up to the CPU and memory limit, shared fairly by several agents, and calls the agent back when results are in, so it can work on something else meanwhile. Covers choosing parameter ranges, specs and corners, comparing topologies, choosing a search method (random exploration, Bayesian, CMA-ES, local tuning), judging results, handing studies to sub-agents, and what to do when the connection fails. Use it for sweeps, PVT corners, Monte Carlo, optimization or sizing of OTAs, op amps, comparators, oscillators, bias circuits and other blocks, or whenever simulations take longer than a few seconds."
---

# Background simulations and automatic sizing

A manager process in the container queues simulations, runs as many in parallel as CPU cores and memory allow, and
stores every result in `/foss/designs/.mcp_sims`. It starts by itself on first use. You submit work, do something
else, and `sim_wait` returns when the results are in. Every simulation is its own process: if the manager or your
session dies, running simulations finish and their results are kept.

If the `sim_*` and `study_*` tools are missing, the user has a server older than 3.2: ask them to re-run the
installer. Until then use `start_job` and `job_status`.

## Which tool

| you want | use |
|---|---|
| one simulation of a few seconds | `ngspice_run` |
| a sweep, corners, Monte Carlo, slow or many runs, with values you choose | `sim_submit` |
| sizes that meet specs, or a comparison of topologies | `study_start` |
| to be called back | `sim_wait` |
| a look without waiting | `sim_status`, `study_status` |
| tables, a CSV | `sim_results` |
| to change or end something | `study_update`, `sim_stop` |

## Prepare the testbench

1. Write one netlist with all analyses. Values to vary are top-level `.param` names, or `{{name}}` where a `.param` cannot
   go. Leave out `.control`: the tool adds it.
2. Get metrics from `.meas` lines, from `measure` (calls of `measure_waveform`: gain, ugf, pm, slew, settling, noise...)
   and from `derive` (formulas such as `{"power": "-vdd*idd"}`). Noise comes from `measure`: ngspice has no `.meas noise`.
3. Two copies of the circuit in one deck, one in open loop for AC and one in unity gain for the step, cost little and give
   all op amp specs in one run.
4. Run it once with `sim_submit` (or `ngspice_run`) with hand-calculated sizes and check that every metric appears and
   is plausible, sign included. A study on a wrong testbench optimizes the mistake. Gain far below 0 dB with
   transistors in triode in most runs usually means feedback to the wrong input. With several analyses in the deck, give
   `measure` entries of kind `stats` the `plot` they mean (e.g. `"plot": "op"` for the supply current).
5. Set `op_devices` (e.g. `["^x1\\."]`) and require `sat_margin` ≥ 0.05. **Searches exploit whatever you do not specify**:
   in testing, a two-stage op amp met every spec in every corner with its tail source in triode.

## Sweeps with sim_submit

```
sim_submit(name="cl", netlist="tb.spice", pdk="ihp-sg13g2",
           param_sets=[{"cl": "0.5p"}, {"cl": "1p"}, {"cl": "2p"}],
           corners={"tt": {}, "ss_hot": {"temp_c": 125, "lib": {"mos_tt": "mos_ss"}, "params": {"vdd": 1.08}}})
... other work ...
sim_wait(ids=["cl"])
```

Runs = param sets × corners. `sim_results(ids=["cl"], sort="-gain_db", csv="cl.csv")` gives the table again.
`command` runs anything else instead of ngspice (Xyce, a Python testbench): it prints `name = value` lines.

## Sizing with study_start

```
study_start(name="ota", pdk="ihp-sg13g2",
  topologies={"mirror": {"netlist": "tb_mirror.spice", "params": {...}}, "miller": {"netlist": "tb_miller.spice", "params": {...}}},
  params={"ib": {"min": "2u", "max": "50u"}, "w1": {"min": "1u", "max": "60u", "step": "0.01u"}, "m": {"min": 1, "max": 8, "int": true}},
  specs={"gain_db": {"min": 50}, "ugf": {"min": "50meg"}, "pm": {"min": 60}, "sat_margin": {"min": 0.05}},
  objective={"minimize": "power"}, corners={...}, measure=[...], derive={...}, op_devices=["^x1\\."])
```

**Ranges.** Take the centre from `gmid_lookup` or a hand calculation and go a factor of 3 to 10 each way. Do not vary
what symmetry fixes: one parameter for both halves of a pair. Fewer parameters means a faster search: 5 to 13 is
comfortable. Use the PDK's grid as `step`, and its minimum as `min`. Give a hand calculation as `start_points`.

**Specs and objective.** Specs come first; the objective counts only once all are met. Both are judged in the worst
corner. The first corner is the typical one. Put the corners that hurt in (slow/hot/low supply, fast/cold/high supply);
three are usually enough for the first search. The winner still has to pass all the others: see "Judge the result".

**Method.**

| situation | `method` |
|---|---|
| not sure, new circuit, several topologies | `auto` (default) |
| first look at what is possible, no assumptions | `explore`: well-spread random points, halves the topologies |
| simulations of minutes, up to ~20 parameters | `bayes`: a model of every metric picks the next points |
| simulations of a second, many parameters, or rough results | `cmaes`: a population that moves and reshapes |
| good design in hand, nudge it, or sensitivities wanted | `local` with `start_points`: tries each parameter up and down, then steps along the best direction |

`auto` chains them: random points first, so that it does not settle in the nearest local optimum; then guided search from
distant starting points, one per topology, dropping topologies that stay behind only after they were tuned; then local tuning
of the best point. After a change of topology, start a new study; for a small change of specs, use `study_update`, which
scores the known points again.

**Budget.** The default is 40 points per parameter, half as many again for every further topology. For slow simulations
estimate: points × corners × seconds / slots (`sim_status` shows the slots). A spec limit close to what the circuit can do
needs the whole budget; `stop_at_specs` ends early.

## While it runs

- Go on with work that does not depend on the result: layout of a finished block, the next testbench, the report.
- Then call `sim_wait(ids=[...])`. It blocks and costs nothing. `mode="any"` returns at the first finished one;
  `until="specs_met"` returns when a study first meets its specs.
- `STILL RUNNING` means the client's time limit for a call came first. Call it again. Do not poll `sim_status` in a loop.
- Results of any of your runs are also announced at the end of other tools' answers.
- If your client has a background shell that wakes you when a command ends (Claude Code does), run the "shell form of the
  wait" printed by `sim_submit` and `study_start` there, through `docker exec <container>`.
- Start several studies or batches at once if they answer different questions. They share the slots evenly, so ten studies
  take ten times longer each: more studies do not mean more throughput.

## Judge the result

`study_status` shows the best point against the specs. Before you use it:

1. **`AT THE EDGE OF THE RANGE`**: the optimum may lie outside. Widen that range with `study_update(params=...)`, unless it is
   a limit of the technology (minimum length).
2. **Specs not met**: read which one is missed and by how much. If one metric stays stuck while the rest have room, the
   topology cannot do it: change topology or the spec. If everything moves slowly, add budget, or run another study with
   another `seed`: a search is partly luck, and one failed study does not prove that a spec is impossible.
   Tell the user when a spec has to give; never relax it silently.
3. **`failed`, "never measured"**: a spec or the objective had no value in any point. Correct the testbench and start again.
   **Many failed runs**: read a log (`study_status` names the reasons). Usually convergence, a wrong range, or a metric that
   does not exist for bad circuits.
4. **Too good**: simulate the winner by itself. The study folder has `best/<corner>.spice`: run `op_report` (every transistor
   saturated, currents as planned) and `measure_waveform`, and look at the waveforms.
5. **Sign off in all corners.** A search pushes the design right up to the limits, so expect small misses in corners it never
   simulated. Run process × temperature × supply with `sim_submit` on `best/<typical>.spice`. If some miss, start a new study
   from the winner (`start_points`) with ranges around it and those corners added, then repeat the sign-off. In testing, an op
   amp sized in 3 corners missed slightly in 45 (gain 49.3 instead of 50 dB, phase margin 59.0°); a second study with 7
   corners passed all 45. Add Monte Carlo for offset and yield: a study does not cover mismatch.
6. Sizes from a study are a starting point for layout: check matching, minimum lengths in current mirrors, and fingers.
   After extraction, a `local` study on the extracted testbench repairs small losses.

`sensitivities` (after local tuning) say what each parameter does to each metric: use them to explain the design and to fix a
missed spec by hand.

## Several agents

All agents share one manager and its slots, with turns by agent. You see and stop only your own work;
`all_agents=true` shows the rest. Another agent's study can be read by name. `study_update(name=..., action="adopt")` takes
over a study whose agent is gone. Use `force` only if the user asked for it.

**Sub-agent pattern.** For a long study in a client that has sub-agents, give one sub-agent one study: its name, the specs, what
it may change (ranges, budget, method) and what it must not (specs, topology). It waits, steers, checks the winner as above,
and reports sizes, worst-case table and doubts. You keep working. Do not start a sub-agent for every simulation: the
manager does that part.

## When something fails

The tools try, in this order: the running manager; starting a manager (one starts, whoever asks); running
simulations directly without a manager, still within the slot limit. The answer says when the last one happened: `sim_submit`
then still works, studies need the manager.

| message or symptom | do |
|---|---|
| container not running | ask the user to start it, then repeat the call. Finished results are still there; interrupted runs are repeated and studies continue |
| the tool call timed out | the work goes on. `sim_status`, then `sim_wait` again. Do not submit again |
| you lost the names (new session, context gone) | `sim_status(all_agents=true)` |
| `failed` | the reason and the end of the log are in the answer; the folder has `deck.spice` and `log.txt` |
| simulations wait although cores are free | memory is short (`sim_status` shows it), or other programs use the CPU |
| manager misbehaves | its log is `/tmp/iic_sim_*/manager.log` in the container; running simulations survive the end of the manager, and the next call starts a new one |

Settings (environment of the MCP server): `IIC_SIM_SLOTS` (parallel runs, default cores − 2), `IIC_SIM_DIR` (results folder),
`IIC_WAIT_S` (longest wait per call), `IIC_AGENT` (your name among the agents).
