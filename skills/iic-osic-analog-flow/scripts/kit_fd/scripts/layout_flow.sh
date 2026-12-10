#!/bin/bash
# build -> DRC -> LVS -> GDS -> PEX for the telescopic OTA (gen must have run once before)
source /foss/designs/sky130_tele_ota/env.sh
CELL=tele_ota
cd $PROJ/scripts && python3 build_layout.py build || exit 1
cd $PROJ/layout && magic -dnull -noconsole -rcfile $MAGICRC drc.tcl 2>&1 | grep -E "DRC_TOTAL|DRC_TYPE"
magic -dnull -noconsole -rcfile $MAGICRC extract_lvs.tcl > /dev/null 2>&1
cd $PROJ/lvs && netgen -batch lvs "${CELL}_ext.spice ${CELL}" "${CELL}_sch.spice ${CELL}" $NETGEN_SETUP lvs_report.txt > netgen.log 2>&1
grep -E "Number of devices|Number of nets" lvs_report.txt | tail -2
grep -A1 "Final result" netgen.log | tail -1
echo "property lines: $(grep -ci 'property' lvs_report.txt) (1 = 'Resolving symmetries by property value')"
cd $PROJ/layout && magic -dnull -noconsole -rcfile $MAGICRC write_gds.tcl > /dev/null 2>&1 && ls -la $CELL.gds
bash $PROJ/scripts/run_pex.sh
