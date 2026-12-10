#!/bin/bash
# Gate-level simulation of a LibreLane netlist with the sky130_fd_sc_hd functional models.
# Usage: sim_gls.sh [run_tag] [nl|pnl]      (default: last run, nl = unpowered netlist)
# The testbench is reused unchanged; guard $dumpvars with `ifndef NO_VCD` to keep it fast.
PROJ=${PROJ:-$(cd "$(dirname "$0")/.." && pwd)}
source "$PROJ/env.sh"
TAG=${1:-$(ls -t "$PROJ/librelane/runs" | head -1)}; KIND=${2:-nl}
NL=$PROJ/librelane/runs/$TAG/final/$KIND/$DESIGN.$KIND.v
[ -f "$NL" ] || { echo "missing $NL"; exit 1; }
mkdir -p "$PROJ/sim/gls" && cd "$PROJ/sim/gls"
DEFS="-DFUNCTIONAL -DUNIT_DELAY=#1 -DNO_VCD"
[ "$KIND" = pnl ] && DEFS="$DEFS -DUSE_POWER_PINS"   # pnl needs VPWR/VGND driven by the TB
echo "netlist: $NL ($(grep -c "${STD_CELL_LIBRARY}__" "$NL") cell instances)"
iverilog -g2012 -Wno-timescale -Wno-implicit-dimensions $DEFS -o gls_$KIND.vvp \
    "$CELL_VERILOG/primitives.v" "$CELL_VERILOG/$STD_CELL_LIBRARY.v" "$NL" "$TB" 2>&1 \
    | grep -vi 'warning' | head -20
vvp -n gls_$KIND.vvp
