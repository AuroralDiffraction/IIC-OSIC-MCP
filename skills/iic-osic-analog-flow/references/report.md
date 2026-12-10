# IEEE report (built on Claude's side)

## Toolchain
Claude's sandbox has pdflatex, circuitikz, siunitx v3 and pgfplots, but not IEEEtran. Install it with
`sudo -n apt-get update -q && sudo -n apt-get install -y -q --no-install-recommends texlive-publishers`
(without the update, apt reported "no installation candidate"). The container has no LaTeX.

## Templates (`assets/report_template/` single-ended, `assets/report_template_fd/` fully differential)
The FD template has figures for the CMFB loop gain and CM step (`cmfb`), swing vs differential output and
A0/CM error vs input CM (`dc`), PVT for both loops (`pvt`) and Monte Carlo offset plus CMRR/PSRR CDFs (`mc`).
Its text cites `data/iterations.json` (design-iteration table) and `data/diag.json` (layout iteration).

### Single-ended template
- `plots.py` reads `data/bundle.json` (from `export_bundle.py` in the container, transferred via
  screenshot) and writes vector PDFs to `figs/`: gmid, optimization, bode, rejection, dc, tran, noise,
  pvt_mc. It is styled for IEEE: Times, 8 pt, 3.45 in single column, two panels for `figure*`.
  It also prints the white-noise and 1/f-corner numbers.
- `schematic.tex`: CircuiTikZ drawing of the folded cascode and its bias network (`\input` inside
  `\resizebox{0.98\textwidth}{!}{…}`). Tricks that made it clean: `tripoles/mos style/arrows`,
  `anchor=S/D` to stack devices, `xscale=-1` for the mirrored half, gate-net labels instead of long wires,
  device names placed above the gate terminal, and `\usetikzlibrary{calc}`.
- `main.tex`: IEEEtran conference paper. Sections: Introduction; Circuit Design (specs, topology with
  equations, bias, gm/Id sizing); Gain Optimization; Pre-layout results; Layout (generation,
  verification, supply-routing iteration); Post-layout; Conclusion; references. Every number in it
  belongs to the reference design: rewrite it from the new bundle, never leave stale values.

Build with `pdflatex main.tex` twice, then `grep -E '^!|Overfull|undefined' main.log`.

## Pitfalls
- siunitx v3: `\SI{73.8 x 63.6}{…}` is an error, so write `$73.8\times63.6$\,\si{\micro\meter}`. Don't mix
  macro prefixes with literal units (`\micro m` → `\micro\meter`, `k\ohm` → `\kilo\ohm`,
  `V/\micro s` → `\volt\per\micro\second`). Put subscripts outside: `\SI{77}{\micro\volt}$_\text{rms}$`.
- `\input{rows.tex}` directly before `\bottomrule` gives "Misplaced \noalign": inline the rows.
  Check the column count matches the spec.
- Wide equations overflow a column: split them with `align` and `\nonumber`.
- Tables: `\footnotesize` and `\tabcolsep` 2.4–3 pt for 8-column tables.

## Quality checks (do all three)
1. **Look at every figure and page**: `pdftoppm -png -r 75` for a page overview and 130–150 dpi for
   detail. Legends overlapping curves, annotations off the axes and colliding labels were all found this way.
2. **Cross-check the numbers** against the data with a script: format each metric as the text does
   and assert that the string occurs in `main.tex`. This caught a corner maximum rounded from the log
   (78.05 → "78.1") when the data said 78.049 → "78.0".
3. **Stay honest**: list targets only for specs set before the design; state where targets are
   missed (e.g. GBW < 40 MHz in 5 of 45 corners, all at 125 °C); compare hand analysis with simulation
   (74.4 vs 76.1 dB, explained by g_mb); don't present an explanation you didn't verify.

Deliver the PDF plus a zip of the source (`main.tex`, `schematic.tex`, `plots.py`, `figs/`,
`data/bundle.json`). Check that the zip rebuilds standalone. The author line used the user's name,
so tell them they can change it.

## Data-filled text (FD template, recommended for new reports)
`assets/report_template_fd/` writes the prose once in `main_template.tex` with `<<key>>` markers;
`gen_tex.py` computes every value from `data/bundle.json` (nominal, corners, Monte Carlo, CMFB loop,
hand analysis from the OP, layout diagnostics), builds the device and iteration tables, and writes
`main.tex`. It aborts on an unknown marker, and it **asserts the claims the prose makes** (for example
"GBW < 70 MHz only at 125 °C", "no CM peaking", "no signal-path device in triode", "the diag numbers
match the suite run on the same netlist"), so a rerun with new data either produces a consistent
report or fails loudly. Build: `python3 plots.py && python3 gen_tex.py && pdflatex main && pdflatex main`.
Lessons from the FD report:
- siunitx rejects math-mode numbers (`\SI{$-14.8$}{...}`): emit plain numbers and wrap negative values
  used in running text in `\num{}`.
- Wide 4- and 6-column tables in one IEEE column: `\resizebox{\columnwidth}{!}{...}` around the tabular.
- Peak values from AC magnitude include the DC level: report peaking as max − DC.
- The CMFB loop-gain figure and corner scatter come from `report_data.py` (design.json), not from the
  suite, because the loop can only be broken in the Python-generated netlist.
- A dry run with placeholder data (never shipped) catches LaTeX errors while long suites still run.
- Explanatory prose needs markers too, not only the metrics. Two hand-written explanations were wrong
  when checked: a CMFB headroom of "0.17 V" (computed from the OP: 24 mV for the LVT pair, about 0.05 V
  for regular devices) and k·gm_c = 118 µS (computed: 107 µS). If a sentence says *why*, compute the
  quantity it relies on in `gen_tex.py` and assert the direction of the claim.
- Singular/plural: emit the noun with the count (`<<prec_nlow>> <<prec_nlow_word>>`), not "corner(s)".
- Float placement in IEEEtran: eight `figure*` floats pushed figures to the last pages. Merging related
  panels (PVT + Monte Carlo as one 2×2 `figure*`) and moving the gm/Id plot to a single column
  (two stacked panels) kept every figure near its text; the report is 7 pages.
- Proofread the rendered pages at 130 dpi after every rebuild: annotations drawn outside the axes,
  `G\ohm` (must be `\giga\ohm`) and wording slips were only found that way.
