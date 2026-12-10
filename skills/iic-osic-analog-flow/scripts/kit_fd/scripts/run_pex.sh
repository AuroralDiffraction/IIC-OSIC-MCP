#!/bin/bash
# RC + C-only parasitic extraction of the routed layout, then rename the flat cell for simulation.
source /foss/designs/sky130_tele_ota/env.sh
CELL=tele_ota
rm -f $PROJ/pex/${CELL}_flat.*
cd $PROJ/pex
magic -dnull -noconsole -rcfile $MAGICRC $PROJ/layout/extract_pex.tcl
for v in rcx cx; do
  sed "s/${CELL}_flat/${CELL}/g" ${CELL}_${v}.spice > ${CELL}_${v}_sim.spice
done
grep "^.subckt ${CELL} " ${CELL}_rcx_sim.spice
echo "R: $(grep -c '^R' ${CELL}_rcx_sim.spice)  C: $(grep -c '^C' ${CELL}_rcx_sim.spice)  X: $(grep -c '^X' ${CELL}_rcx_sim.spice)"
