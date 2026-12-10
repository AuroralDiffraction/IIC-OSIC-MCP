# Report (IEEE conference style, built on Claude's / the user's side)

## Toolchain
The container has no LaTeX. The user's Windows PC had TeX Live 2024 (IEEEtran, siunitx, booktabs, TikZ)
and Python 3.12 with matplotlib and PyMuPDF; check with `kpsewhich IEEEtran.cls` and
`python -c "import matplotlib, pymupdf"`. In a Linux sandbox install IEEEtran with
`apt-get update && apt-get install -y texlive-publishers` (the update is required).
If the designs folder is not shared, transfer `report/data/bundle.json` and the PNGs with the
screenshot channel described in the iic-osic-tools skill's `references/container-and-mcp.md`
(MCP server 2.0: `view_image` returns PNGs directly).

## Pipeline
```text
container:  sim_rtl.sh | tee logs/sim_rtl.log
            sim_gls.sh <tag> > logs/sim_gls_<tag>.log
            render_layout.py → report/img/<top>_full.png, _zoom.png
            plot_vcd.py (or a design-specific plot) → report/img/wave*.png
            report_data.py <tag> → report/data/bundle.json
host:       plots.py → figs/*.pdf          (corners, iterations, tolerance/feature plot, power)
            gen_tex.py → main.tex          (fills <<markers>>, asserts the claims)
            pdflatex main; pdflatex main
            render_pages.py main.pdf 130 pages_hi   → proofread every page
```

## Template (`assets/report_template/`)
`main_template.tex` is the UART report with `<<marker>>` placeholders: abstract, Introduction,
Architecture (TikZ block diagram, register map, baud equation and table, FIFO, TX/RX), Verification (test
table, waveform, tolerance), Implementation Flow (tools, config), Timing Closure (iteration table and
narrative), Sign-off Results (summary table, layout figure, corner slacks, timing and power), Discussion and
Limitations, Conclusion, references. For a new design keep the structure and the flow, timing-closure and
sign-off sections, and rewrite the architecture and verification prose.

`gen_tex.py` computes every value and **asserts every claim the prose makes**: all nine corners positive,
zero slew/cap/fanout/DRC/LVS/XOR/antenna, the limiting corner and path endpoints, which run fixed what,
the tolerance window, the order of power groups. If new data contradicts a sentence, generation fails
instead of shipping a wrong report. It caught a draft sentence claiming "no hold buffers were needed"
(the resizer log showed 154), which became a generated statement. The rule from the analog skill holds:
**if a sentence says why, compute the quantity it relies on and assert it.**

## Checks
1. Build with no `^!`, `Overfull` or `undefined` lines in `main.log`.
2. Render the pages (PyMuPDF `render_pages.py`, 80 dpi overview, 130 dpi detail) and look at each one:
   table overflow into the next column, legends over data, unreadable layout renders and hyphen minus signs
   were all found this way.
3. Every number traces to `bundle.json`. Don't type numbers into the template.
4. Stay honest in "Discussion and Limitations": I/O-limited critical path, default-activity power,
   unit-delay GLS, die size not optimized, directed (not random) tests.

## Pitfalls
- Tables in one IEEE column: `\footnotesize`/`\scriptsize`, `\setlength{\tabcolsep}{3pt}`,
  `>{\raggedright\arraybackslash}p{…}` for text columns, `\_\allowbreak{}` in long identifiers.
- Negative numbers in text tables: `$-$0.537`, not `-0.537`.
- Wide iteration tables: `table*` with a ragged-right last column.
- Raster figures (layout, waveform) at 150–200 dpi; vector PDFs for plots (Times, 8 pt, 3.45 in).
- Author line: the analog and digital reports used the user's handle; tell the user to change it if
  needed (`REPORT_AUTHOR` environment variable in `gen_tex.py`).
