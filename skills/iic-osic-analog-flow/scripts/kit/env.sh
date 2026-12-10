# Source this before working on the project:  source /foss/designs/sky130_fc_opamp/env.sh
export PDK_ROOT=/foss/pdks
export PDK=sky130A
export PDKPATH=$PDK_ROOT/$PDK
export SPICE_USERINIT_DIR=$PDKPATH/libs.tech/ngspice
export STD_CELL_LIBRARY=sky130_fd_sc_hd
export KLAYOUT_PATH=/headless/.klayout:$PDKPATH/libs.tech/klayout
export PROJ=/foss/designs/sky130_fc_opamp
export MAGICRC=$PDKPATH/libs.tech/magic/sky130A.magicrc
export NETGEN_SETUP=$PDKPATH/libs.tech/netgen/sky130A_setup.tcl
export SKY130_LIB=$PDKPATH/libs.tech/ngspice/sky130.lib.spice
