#!/bin/bash
# Create a digital project from the kit.
# Usage: new_project.sh <kit_dir> /foss/designs/<proj> <top_module> [clock_port] [period_ns]
# Creates rtl/ tb/ librelane/config.json (proven sky130 settings) scripts/ logs/ sim/ report/.
set -e
KIT=$(cd "$1" && pwd); DEST=$2; TOP=$3; CLK=${4:-clk}; PER=${5:-10.0}
[ -n "$TOP" ] || { echo "usage: new_project.sh <kit> <dest> <top> [clk] [period]"; exit 1; }
mkdir -p "$DEST"/{rtl,tb,librelane,scripts,logs,sim,report/img,report/data}
cp "$KIT"/env.sh "$DEST"/
cp "$KIT"/scripts/* "$DEST"/scripts/
sed -i 's/\r$//' "$DEST"/scripts/*.sh "$DEST"/scripts/*.py "$DEST"/env.sh
chmod +x "$DEST"/scripts/*.sh
if [ ! -f "$DEST/librelane/config.json" ]; then
  sed -e "s/__TOP__/$TOP/g" -e "s/__CLK__/$CLK/g" -e "s/__PERIOD__/$PER/g" \
      "$KIT"/librelane/config.template.json > "$DEST"/librelane/config.json
fi
echo "project $DEST (top $TOP, clock $CLK, ${PER} ns) ready."
echo "Next: put RTL in rtl/*.v, a self-checking testbench in tb/tb_${TOP%_top}.v, then:"
echo "  source $DEST/env.sh && bash \$PROJ/scripts/sim_rtl.sh"
