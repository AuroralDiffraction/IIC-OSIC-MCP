# Sizing transistors with the gm/Id methodology

## Why gm/Id
Square-law hand equations are badly off in sky130 for the moderate-inversion biasing most analog
devices use. gm/Id (transconductance efficiency, unit 1/V) replaces the overdrive voltage as the
design variable. Each figure of merit a designer cares about is, to first order, a function of gm/Id
and L only, independent of W:
- **Jd = Id/W**, the current density, sets W for a given current: W = Id / Jd(gm/Id, L);
- **gm/gds**, the intrinsic gain, sets the achievable stage gain;
- **fT = gm/(2π·Cgg)**, the transit frequency, sets speed and parasitic poles;
- **VGS** and a rough **Vdsat ≈ 2/(gm/Id)** (strong inversion), which set headroom.

So the procedure is: choose gm/Id and L per device from the circuit's needs, read the current density
from a lookup, compute W, then verify in the real circuit. The tables come from simulation of this PDK,
so they include short-channel effects, velocity saturation and the moderate-inversion transition.

## The tools
- `$PROJ/scripts/char.py` (kit: `scripts/kit/scripts/char.py`) sweeps VGS for nfet_01v8 and pfet_01v8 (W = 4 µm, |VDS| = 0.6 V, L = 0.15, 0.5,
  1, 2 and 4 µm, tt, 27 °C). It saves `sim/char/char_{n,p}.txt` and `gmid.png` and prints a summary.
  For another device type (lvt, 3.3 V devices) or VDS, copy the script and change `mod`, `vds` and `LS`.
- `$PROJ/scripts/gmid_lookup.py`:
  - `table [n|p]`: Jd, gm/gds, fT and VGS at gm/Id 6–20 for every L.
  - `size <n|p> <L> <gm/Id> <Id_uA>`: W, gm, gds, ro, fT, VGS and estimated Vdsat for one device.
  - `curve <n|p> <L>`: the raw curve.

## Choosing gm/Id and L by role
| role | gm/Id (1/V) | L | reasoning |
|---|---|---|---|
| Input pair | 14–18 (moderate inversion) | 0.5–1 µm | maximise gm per µA, which sets GBW = gm/2πCL and input noise; above about 20 you reach weak inversion, W grows fast and fT collapses |
| Current sources (tail, folding, mirrors) | 8–12 | 1–2 µm | low gm per current means less noise and less mismatch current, and a larger Vdsat; long L gives high ro |
| Cascodes | 11–14 | 0.5–1 µm | need gm·ro, not raw ro; moderate inversion keeps VGS (headroom) small; they set the folding-node pole, so avoid excessive W·L |
| Bias diodes setting cascode gates | 3–5 (strong inversion, narrow and long) | 1–3 µm | they generate a VGS = Vth + extra; tune their L to set the headroom of the device below the cascode |
| Switches, digital | low | Lmin | (not this flow) |

What the sky130 numbers mean in practice (`gmid_lookup.py table`):
- Intrinsic gain grows with L much faster for pfet (gm/gds ≈ 97 → 273 → 454 for L = 0.5 → 1 → 2 µm at
  gm/Id = 12) than for nfet (95 → 124 → 166). Long PMOS cascodes and sources are the cheapest gain.
- fT falls roughly as 1/L²: an nfet at gm/Id = 12 drops from 4 GHz (L = 0.5) to 0.28 GHz (L = 2). Keep
  devices on high-frequency nodes (input pair, folding cascodes) short enough that their parasitic poles
  stay above about 3× GBW.
- The PMOS |Vth| is about 1.0 V, so every PMOS in a stack costs about 1.1–1.25 V of VSG at gm/Id 9–13.
  Budget headroom before choosing a topology.

## Procedure (as used for the folded-cascode reference)
1. **Specs to currents.** GBW = gm1/(2π CL) gives gm1 = 2π·50 MHz·2 pF ≈ 0.63 mS. At gm/Id = 16,
   that is Id1 ≈ 40 µA, so the tail is 80 µA. Slew rate = Itail/CL = 40 V/µs.
2. **Pick gm/Id and L per role** (table above), then size each device:
   `gmid_lookup.py size n 1 16.8 38.5` gives W ≈ 38 µm (the circuit ended at 32 µm),
   `size p 1.5 9.6 89` gives W ≈ 106 µm (the circuit used 108 µm), and
   `size p 1 12.5 50.5` gives W ≈ 85 µm (the circuit used 80 µm).
3. **Headroom check by hand** with the VGS and Vdsat from the lookup. For the PMOS stack:
   VDD − VSD,3 − VSG,5 ≥ the cascode-bias voltage the NMOS sink can tolerate. This is where the 1.0 V PMOS
   threshold forced gm/Id ≈ 13 on the NMOS bias family (lower Vdsat), wider PMOS cascodes, and a tuned
   Vbpc diode.
4. **Build the netlist** in `design.py` (TOPO, BASE) and run `python3 design.py op`. Read the table:
   per device, gm/Id, Vds − Vdsat and gm/gds. Compare with what you intended.
5. **Correct.** If gm/Id is off, scale W (gm/Id rises as W grows at fixed current). If the margin is under
   about 0.1 V, the device is near triode: its gm/gds collapses and the gain with it. Fix the bias
   voltage, not the device.
6. **Gain optimization.** Scale L and W together (`design.scale`) so gm/Id, and hence the bias points,
   stay put while ro rises. That is exactly what `optimize.py` does.
7. **Finish with corners** (ss/125 °C and ff/−40 °C at minimum). The bias margins move by ±50 mV.

## How far to trust the lookup
The tables are taken at |VDS| = 0.6 V with the source at the bulk. In a circuit:
- **The VDS margin changes gm/gds dramatically.** M3 is predicted at 281 for VDS = 0.6 V but measures 110
  at 0.15 V above Vdsat. gm/gds from the table is an upper bound unless the device sits well inside
  saturation.
- **Body effect** (source above bulk, as in the input pair and NMOS cascodes) raises Vth and shifts the
  current density for a given gm/Id by 10–20 %. The input pair needed W = 32 µm instead of 38 µm.
- Finger count and junction capacitance aren't in the table; they matter for the poles, not for sizing.
- Expect first-cut W within about 20 %, then converge with `design.py op` in one or two iterations.
  That is the point of the method: a short iteration loop instead of blind parameter sweeps.

## Matching and noise reminders
- Mismatch scales as 1/√(W·L) (Pelgrom). Current sources at low gm/Id and large area keep
  mirror-induced offset low: offset ≈ (gm,mirror/gm,in)·ΔVth,mirror. In the reference, σ(Vos) was 2.4 mV.
- Thermal noise referred to the input of the folded cascode is about (4kTγ·2/gm1)·(1 + gm3/gm1 + gm9/gm1).
  A high gm/Id on the current sources raises the bracket (2.3 in the reference), so lowering their gm/Id
  is the noise knob.
- Flicker noise favours large-area PMOS input pairs. The reference's 1/f corner was about 0.4 MHz,
  dominated by the current sources.
