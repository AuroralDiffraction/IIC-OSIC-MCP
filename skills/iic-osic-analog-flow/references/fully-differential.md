# Fully differential OTAs: CMFB, testbenches, bias tracking

Learned on the telescopic-cascode OTA (`examples/tele_ota/`, kit overlay `scripts/kit_fd/`). Everything
here also applies to fully differential folded cascodes and two-stage FD amplifiers.

## Pinout and conventions
`.subckt <cell> vdd vss inp inn outp outn vocm ibias`. Port index = this order (layout labels too).
Sign convention: vod = v(outp) − v(outn) = +A·(v(inp) − v(inn)), so `inp` drives the branch whose
drain is `outn`. Keep this in TOPO, the symbol and the testbenches, or the servo below becomes
positive feedback.

## CMFB: two-pair continuous-time sense (Johns & Martin)
Two NMOS pairs, each comparing one output with `vocm`; output-side drains to a diode MCD1, vocm-side
drains to a diode MCD2 whose gate (`vcmfb`) drives part of the PMOS loads. Sign check: output CM up
→ vocm-side current down → VSG(MCD2) down → vcmfb up → PMOS current down → CM down (negative).
Key facts, all confirmed in simulation:
- **Exact sense for purely differential swing**: the pair transfer is odd, so the two vocm-side
  currents sum to Ic until one pair fully steers (|v| > √2·Vov). Pick the sense-pair gm/Id from
  the per-side swing (gm/Id ≈ 8 gave ±0.35 V).
- **Headroom**: the sense-pair tail sits at Vocm − VGS. With regular NMOS at Vocm ≈ 0.9 V (1.62 V
  corner) the tail sinks went into triode. `nfet_01v8_lvt` saves ~0.12 V of VGS (0.735 vs 0.855 V at
  gm/Id 8, L = 2, VSB 0.25 V). Use `LVT = {...}` and `model(m)` in design.py; the symbol is
  `sky130_fd_pr/nfet_01v8_lvt.sym`, the gencell `sky130::sky130_fd_pr__nfet_01v8_lvt`, and every
  regex that parses `@m.xop.x<dev>.msky130_fd_pr__nfet_01v8[...]` must accept `(_lvt)?`.
- **Split the PMOS loads** into a fixed part (gate vbp) and a CMFB part (gate vcmfb): 4 + 3 units of
  10 µA per side here. The CMFB node then carries only the small devices' gate cap, so its pole stays
  well above the CM loop UGB. Lengthening the CMFB-controlled devices cost CM phase margin
  (Lps 1 → 2 µm: 78.9° → 57.3°); lengthen only the fixed part (and its mirror) for gain.
- **CM accuracy is set by k·gm_c, not by loop gain**: a current mismatch ΔI between PMOS loads and
  tail/2 needs an output CM error ΔV = ΔI/(k·gm_c), with k·gm_c = I_cmfb_part·(gm/Id)_sense/2
  (≈ 107 µS per side here, so 1 µA ↔ 9.4 mV). Raising the CMFB pair current alone does not help.
- **Vocm tracking gain ≠ 1**: finite r_o of the sense-pair tails makes v(oc)/v(ocm) ≈ 1.04.
  Harmless; longer tail L reduces it.
- Results (tt): CM loop T0 73.8 dB, f_u 7.8 MHz, PM 76.3°; closed-loop Vocm → Voc bandwidth 11.3 MHz,
  50 mV step without overshoot. Over 45 corners: T0 63.6–79.5 dB, f_u 5.1–10.1 MHz, PM 73.9–80.6°, no
  closed-loop peaking. The sense pairs dip ≤ 59 mV into triode at the 1.62 V, −40 °C corners and the loop
  still works.
- **Mismatch hurts CM accuracy**: Monte Carlo σ(output CM error) = 18.8 mV (schematic) with this
  k·gm_c. If the application needs a tight output CM, give the CMFB more of the load current or more
  sense-pair gm/Id (within the swing limit), or let it also trim the tail.

## CMFB loop gain: Middlebrook double injection (pre-layout)
`design.py` builds a variant subckt (`cmbreak=True`) where the CMFB-controlled gates go to an extra pin
`vcmg` and `vcmfb` is exposed. Testbench: `Vmi vcmfb nn 0` (measures i1), `Vtv vcmg nn ac` (voltage
injection, i2 = −i(Vtv)), `Iti 0 nn ac` (current injection). Two AC runs:
Tv = −v(vcmfb)/v(vcmg) with Vtv on; Ti = −i1/i2 = i(Vmi)/i(Vtv) with Iti on;
**T = (Tv·Ti − 1)/(Tv + Ti + 2)** (exact for any source/load impedance at the break). `wrdata` of complex
AC vectors writes (x, re, im) per vector. Plain voltage injection is wrong here because the gate load
is not ≫ 1/gm of the diode at the CM loop UGB.
For extracted netlists (no break possible) use the closed-loop view in `sims.py t_cm`: AC on vocm →
output CM (DC tracking, −3 dB BW, peaking) and a 50 mV vocm step. Overshoot → equivalent 2nd-order PM;
with no overshoot the formula saturates at 76.3°, so report "no overshoot".

## Testbenches (scripts/kit_fd/scripts/sims.py)
| test | setup | notes |
|---|---|---|
| open-loop AC | **DC servo**: `Ep inp cmi vx 0 0.5`, `En inn cmi vx 0 -0.5`, `Vd vx vfb dc 0 ac 1`, `Efb fbe 0 outn outp 1`, `Rfb fbe vfb 1e9`, `Cfb vfb 0 10` | τ = 1e10 s: DC loop closed (offset servoed, vod = Vos), open at ≥ 1 Hz. Input CM set by `Vcmi` independently of Vocm (an inductor loop cannot do that) |
| offset (MC) | same servo, `op` | vod(DC) ≈ input-referred Vos |
| CMRR / PSRR | one run, `alter @vd[acmag]=0`, `alter @vcmi[acmag]=1`, then `@vdd`, `@vss` | schematic gives −170 dB (symmetric): only Monte Carlo (or layout asymmetry) gives meaningful dm numbers; also report CM-out terms (input CM → output CM, supply → output CM) |
| output swing | servo sets vod = vd; **per point** `alter vd = x`, `op`, `ac lin 1 10 10` (Python-unrolled, 81 points) | a servoed DC sweep with reltol 1e-7 lost convergence mid-sweep; per-point AC is robust. Range where gain ≥ A0/2 and ≥ 60 dB |
| input CM range | `alter vcmi = x` per point, A0 and output CM error | criterion: A0 within 3 dB of nominal **and** |CM error| < 25 mV |
| transients | `Cs = Cf = 1 pF` plus `Rs = Rf = 1 GΩ` in parallel (DC dividers match the AC ones, so no slow tail); each half inverts, the crossed feedback makes vod/vid = +1; source CM = 2·VICM − VOCM | small 0.1 V and large 0.8 V differential steps; vod and CM disturbance **relative to the pre-step CM** (relative to Vocm it mixes in the static CM error) |
| slew rate | slope of the **15–45 %** part of the large-step transition | 10–90 % includes linear settling (the step is only partly slew-limited at this swing), and the peak derivative catches the Cs→Cf feedthrough jump of the input edge (234 V/µs artefact). 15–45 % gave 49.3 V/µs vs 54 V/µs from I_tail/C_eff |
| noise | servo, `noise v(outp,outn) Vd ...` | input-referred differential |
| PVT | AC + CM closed loop per corner, VICM fixed, **VOCM = VDD/2 + 0.1 V** | Vocm midway between the ground-referred NMOS limit and the VDD-referred PMOS limit |

`alter` syntax that works in batch ngspice: `alter @v1[acmag] = 0` (AC magnitude), `alter v1 = 0.5`
(DC value). Unroll loops in Python (`let a{k} = ...`, `print a{k}`) rather than `foreach`.

## Telescopic headroom at 1.8 V (sky130)
Stack: tail (Vdsat 0.10) + input (0.10) + NMOS cascode (0.14) + PMOS cascode (0.15) + PMOS source
(0.17) ≈ 0.66 V of Vdsat, leaving ~0.3 V of swing margin per side after 0.1–0.2 V margins. Results:
±0.40 V differential at −6 dB gain, ±0.62 V above 60 dB, input CM range only 0.84–1.02 V.
Choices that worked: NMOS bias unit at gm/Id ≈ 16 (tail Vdsat ≈ 0.10 V), VICM = 0.9 V, MB5 (vbpc
diode) L tuned to give M7 more VSD.

## Bias tracking: stacked cascode-bias diodes
A single strongly inverted NMOS diode for Vcasn (Vov ≈ 0.6 V) is mobility-dominated: at ss/125 °C/
1.62 V vbnc rose by 0.15 V and squeezed the NMOS cascode to 0.107 V margin (gm/gds 43, A0 73.4 dB).
Two stacked moderate-inversion diodes (MB7 16/1 over MB8 8/1) track the cascode VGS: worst-corner A0
75.2 dB and +0.8 dB at tt. Size them with a corner sweep (`tune_vbnc.py`), not at tt alone. The PMOS
cascode bias (vbpc) stays a single diode; a PMOS stack does not fit in 1.8 V.

## Optimization notes
- Evaluate each candidate at tt **and** ss/125 °C/1.62 V and ff/−40 °C/1.98 V, plus the CMFB loop PM;
  filter on worst-corner PM, GBW and CM PM (`optimize.py comb`).
- Gain sensitivity (one group at a time, W ∝ L): PMOS cascodes +2.2 dB for 0.5 → 1 µm with no PM cost,
  PMOS sources +1.8 dB (1 → 2 µm) but −21° CM PM, NMOS cascodes +1.3 dB (1 → 2 µm) for −11° PM, input
  pair +0.6 dB.
- Worst-corner gain barely moved with L (70.4–73.9 dB over the whole grid) because it was headroom-limited;
  fixing the bias tracking gained more than any length change.
