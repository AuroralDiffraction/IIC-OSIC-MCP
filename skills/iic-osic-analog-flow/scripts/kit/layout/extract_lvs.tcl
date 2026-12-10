cd /foss/designs/sky130_fc_opamp/layout
load fc_opamp -silent
select top cell
extract path /foss/designs/sky130_fc_opamp/layout/ext
file mkdir ext
extract all
ext2spice lvs
ext2spice -p ext -o /foss/designs/sky130_fc_opamp/lvs/fc_opamp_ext.spice
quit -noprompt
