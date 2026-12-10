#!/bin/bash
# usage: run_job.sh <name> <command...>   -> runs detached-friendly, logs to $PROJ/logs/<name>.log
source /foss/designs/sky130_fc_opamp/env.sh
mkdir -p $PROJ/logs
name=$1; shift
cd $PROJ/scripts
echo "START $(date +%T)" > $PROJ/logs/$name.log
"$@" >> $PROJ/logs/$name.log 2>&1
echo "DONE rc=$? $(date +%T)" >> $PROJ/logs/$name.log
