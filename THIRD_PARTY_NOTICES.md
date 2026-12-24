# Licensing and third-party notices

*Summary as of December 2026, for orientation only; it is not legal advice. Each project's own
licence text is authoritative.*

## This repository: MIT
The MCP server (`server/`), the installers (`install/`), the skills (`skills/`), the reference
designs (`skills/iic-osic-analog-flow/examples/`) and the documentation are released under the MIT
licence (see `LICENSE`).

## IIC-OSIC-TOOLS: Apache-2.0, not redistributed here
[IIC-OSIC-TOOLS](https://github.com/iic-jku/IIC-OSIC-TOOLS) is developed by Harald Pretl, Georg
Zachl, Simon Dorrer and contributors at the Institute for Integrated Circuits and Quantum Computing, Johannes Kepler
University Linz (citation: [10.5281/zenodo.14387234](https://doi.org/10.5281/zenodo.14387234)), and is licensed under the
**Apache License 2.0**. This repository:
- contains **no** IIC-OSIC-TOOLS code or image content;
- has the installers **pull** the published image (`hpretl/iic-osic-tools` on Docker Hub) on the
  user's machine, so the image is obtained from its publisher under its own terms;
- can **run** the official prerequisites installers (`https://osic.tools/install.sh`,
  `https://osic.tools/install.ps1`) unmodified, which ask the user before every step;
- re-implements, in its own code, the `docker run` options that the upstream `start_vnc` scripts use
  (ports, designs mount, user, security options) and reuses the upstream container names so either
  tool can manage the container.

Apache-2.0 is compatible with this arrangement: nothing is copied, so no notice obligations arise.
If a future version vendors any upstream file, it must keep that file's Apache-2.0 header, include the
licence text and upstream `NOTICE` (if any), and mark the changes.

### Tools inside the image
The image bundles many tools, each under its own licence: permissive ones (e.g. BSD, MIT, ISC,
Apache-2.0) and copyleft ones (GPL family). The projects that this repository's tools use are
credited in the [README](README.md#credits). This repository doesn't modify or redistribute them. It runs most of them as
separate programs inside the container through `docker exec`, which doesn't make this code part of them.

Some scripts also import Python packages that are installed in the image and not shipped here:

| package | licence |
|---|---|
| NumPy, SciPy, scikit-learn, pycma, scikit-rf, cocotb, Matplotlib | permissive (BSD, Python Software Foundation style) |
| CairoSVG | LGPL-3.0-or-later |
| KLayout (`klayout`, `pya`) | GPL-2.0-or-later; the Python package is marked GPL-3.0-or-later |

These imports don't change the MIT licence of this repository. KLayout's author states on the
[KLayout licence page](https://klayout.de/license.html) that scripts using KLayout, and programs importing its Python
package, are not derived works and may use any licence. Under the stricter reading of the
[GNU GPL FAQ](https://www.gnu.org/licenses/gpl-faq.en.html), such scripts need a GPL-compatible licence, and MIT is one.
Whoever distributes this code together with KLayout, for example in one Docker image, has to meet the GPL's terms for
KLayout, and under the stricter reading for the combination. The author's permission doesn't cover copying KLayout's C++
code; this repository contains none.

Redistributing the image or the tools would bring their terms into play;
see each project. Circuits and layouts you create with the tools are your work; PDK terms (below)
apply to design data derived from a PDK.

## Open PDKs used through the container
| PDK | licence / terms | notes |
|---|---|---|
| SkyWater **sky130A** | Apache-2.0 | used by the reference designs in this repository |
| GlobalFoundries **gf180mcuD** | Apache-2.0 | |
| IHP **ihp-sg13g2**, **ihp-sg13cmos5l** | Apache-2.0 | |
| ICsprout **ics55** | preview release for education and research tapeouts; **commercial mass production prohibited**; DRC/LVS decks are not foundry sign-off | see `ics55/libs.tech/klayout/tech/LICENSE.icsprout55-openpdk` in the container |
| ASU/Arm **asap7** | BSD-3-Clause (BSIM-CMG model ECL-2.0, KLayout DRC deck BSD-2-Clause) | predictive, not manufacturable; Calibre decks are not redistributable and not included |

The reference designs (analog schematics, symbols and testbenches; the UART RTL and testbench; scripts,
example reports and layout renders) were made by the author of this repository with the sky130A PDK.
They reference sky130 device, model and standard-cell names but contain no PDK files.

## Trademarks
SkyWater, GlobalFoundries, IHP, ICsprout, Arm, Docker and Claude are trademarks of their owners. This
project is independent and isn't endorsed by JKU, the PDK providers or Anthropic.
