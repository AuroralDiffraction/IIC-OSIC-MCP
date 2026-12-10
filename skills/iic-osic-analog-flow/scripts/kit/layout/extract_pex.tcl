# Parasitic extraction (R + C, including coupling caps) of the flattened layout.
# Run from the pex/ folder so all .ext/.sim/.res.ext files land there.
cd /foss/designs/sky130_fc_opamp/pex
addpath /foss/designs/sky130_fc_opamp/layout
load fc_opamp -silent
flatten fc_opamp_flat
load fc_opamp_flat
select top cell
extract do local
extract all
ext2sim labels on
ext2sim
extresist tolerance 10
extresist all
ext2spice lvs
ext2spice cthresh 0
ext2spice extresist on
ext2spice -o fc_opamp_rcx.spice
# C-only variant (no series resistance) for comparison
ext2spice extresist off
ext2spice -o fc_opamp_cx.spice
quit -noprompt
