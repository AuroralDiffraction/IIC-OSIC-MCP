# source <proj>/env.sh   -- sets PROJ, DESIGN, TB, PDK settings for the digital kit scripts.
# DESIGN comes from librelane/config.json (DESIGN_NAME); TB defaults to tb/tb_<short>.v
# where <short> is DESIGN without a trailing _top (uart_top -> tb/tb_uart.v), else tb/tb_<DESIGN>.v.
export PROJ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PDK_ROOT=/foss/pdks
export PDK=sky130A
export STD_CELL_LIBRARY=sky130_fd_sc_hd
export DESIGN=$(python3 -c "import json;print(json.load(open('$PROJ/librelane/config.json'))['DESIGN_NAME'])" 2>/dev/null)
short=${DESIGN%_top}
if [ -z "$TB" ]; then
  for c in "$PROJ/tb/tb_${short}.v" "$PROJ/tb/tb_${DESIGN}.v"; do [ -f "$c" ] && TB=$c && break; done
fi
export TB
export CELL_VERILOG=$PDK_ROOT/$PDK/libs.ref/$STD_CELL_LIBRARY/verilog
