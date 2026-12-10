#!/bin/bash
# Bootstrap a new analog design project from a flow kit (or from an existing project).
# usage: new_project.sh <src_dir> <new_project_dir> [cell_name]
#   src_dir : folder holding env.sh, scripts/, layout/*.tcl, xschem/xschemrc, e.g.
#             /foss/designs/_iic_flow_kit      (single-ended kit)
#             /foss/designs/_iic_flow_kit_fd   (kit + fully differential overlay)
#             /foss/designs/sky130_fc_opamp or /foss/designs/sky130_tele_ota (reference projects)
#   cell    : top cell / subckt name (default: the source's cell). All files are renamed consistently.
# Template paths/cells rewritten: sky130_fc_opamp/fc_opamp and sky130_tele_ota/tele_ota, plus the
# source project's own PROJ path (read from its env.sh).
set -e
[ $# -ge 2 ] || { echo "usage: $0 <src_dir> <new_project_dir> [cell_name]"; exit 1; }
SRC=$(cd "$1" && pwd)
DST=$2
mkdir -p "$DST"
DST=$(cd "$DST" && pwd)
SRC_PROJ=$(sed -n 's/^export PROJ=//p' "$SRC/env.sh" | head -1)
if ls "$SRC"/scripts/*.py >/dev/null 2>&1 && grep -q "tele_ota" "$SRC/scripts/design.py" 2>/dev/null; then
  DEF_CELL=tele_ota
else
  DEF_CELL=fc_opamp
fi
CELL=${3:-$DEF_CELL}
mkdir -p "$DST"/{xschem/netlist,sim/char,sim/pre/opt,sim/post,layout,lvs,pex,report/figs,report/data,scripts,logs}
cp "$SRC"/env.sh "$DST"/
cp "$SRC"/scripts/*.py "$SRC"/scripts/*.sh "$DST"/scripts/
[ -f "$SRC"/scripts/final_sizing.json ] && cp "$SRC"/scripts/final_sizing.json "$DST"/scripts/
cp "$SRC"/layout/*.tcl "$DST"/layout/
cp "$SRC"/xschem/xschemrc "$DST"/xschem/
FILES=$(grep -rlI -e "/foss/designs/" "$DST" | grep -v "/new_project.sh$" || true)
for p in "$SRC_PROJ" /foss/designs/sky130_fc_opamp /foss/designs/sky130_tele_ota; do
  [ -n "$p" ] && [ "$p" != "$DST" ] && [ -n "$FILES" ] && echo "$FILES" | xargs -r sed -i "s#$p#$DST#g"
done
for c in fc_opamp tele_ota; do
  if [ "$c" != "$CELL" ]; then
    grep -rlI "$c" "$DST/scripts" "$DST/layout" | grep -v "/new_project.sh$" | xargs -r sed -i "s/$c/$CELL/g"
  fi
done
chmod +x "$DST"/scripts/*.sh
echo "project ready: $DST  (cell: $CELL)"
echo "next: source $DST/env.sh ; edit scripts/design.py (TOPO, BASE, GROUPS) for the new circuit"
echo "      (delete scripts/final_sizing.json when the topology changes)"
