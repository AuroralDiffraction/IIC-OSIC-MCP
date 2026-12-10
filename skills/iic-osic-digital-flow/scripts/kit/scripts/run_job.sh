#!/bin/bash
# Detached long job with a log: run_job.sh <name> <cmd...>
# Log: $PROJ/logs/<name>.log, last line "DONE rc=<n>".
PROJ=${PROJ:-$(cd "$(dirname "$0")/.." && pwd)}
name=$1; shift
mkdir -p "$PROJ/logs"
log="$PROJ/logs/$name.log"
{
  echo "START $(date -Is) :: $*"
  cd "$PROJ" && "$@"
  rc=$?
  echo "DONE rc=$rc $(date -Is)"
} > "$log" 2>&1
