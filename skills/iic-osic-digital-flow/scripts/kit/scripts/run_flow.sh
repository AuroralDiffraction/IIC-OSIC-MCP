#!/bin/bash
# RTL -> GDS with LibreLane (Classic flow), sky130A / sky130_fd_sc_hd.
# Usage: run_flow.sh [run_tag] [extra librelane args, e.g. --to OpenROAD.GlobalPlacement]
# Always launch detached (a full run takes minutes; the MCP relay times out at ~140 s):
#   launch_gui "bash /foss/designs/<proj>/scripts/run_job.sh flow_<tag> bash /foss/designs/<proj>/scripts/run_flow.sh <tag>"
PROJ=${PROJ:-$(cd "$(dirname "$0")/.." && pwd)}
TAG=${1:-run1}; shift || true
cd "$PROJ/librelane"
librelane --manual-pdk --pdk-root /foss/pdks --pdk sky130A --scl sky130_fd_sc_hd \
          --run-tag "$TAG" --overwrite -j 8 "$@" config.json
rc=$?
run="$PROJ/librelane/runs/$TAG"
echo "== final views =="; ls "$run/final" 2>/dev/null
echo "== key metrics =="
python3 "$PROJ/scripts/metrics.py" "$run" || true
# rc=2 means a checker step failed (timing, slew, DRC...); final/ is still written.
exit $rc
