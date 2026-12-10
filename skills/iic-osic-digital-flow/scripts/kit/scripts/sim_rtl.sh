#!/bin/bash
# RTL lint (Verilator -Wall) + Icarus simulation of the self-checking testbench.
# Usage: sim_rtl.sh [extra iverilog args]      Env: DESIGN, TB (see env.sh)
# Testbench convention: print "RESULT: <n> checks, <m> errors" and "TEST PASSED"/"TEST FAILED".
set -e
PROJ=${PROJ:-$(cd "$(dirname "$0")/.." && pwd)}
source "$PROJ/env.sh"
cd "$PROJ"; mkdir -p sim
echo "== verilator lint ($DESIGN) =="
verilator --lint-only -Wall -Wno-DECLFILENAME --top-module "$DESIGN" rtl/*.v && echo "LINT CLEAN"
echo "== icarus simulation ($TB) =="
cd sim
iverilog -g2012 -Wall -Wno-timescale -o tb.vvp "$@" "$TB" ../rtl/*.v
vvp -n tb.vvp | grep -v '^VCD'
