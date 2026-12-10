cd /foss/designs/sky130_fc_opamp/layout
load fc_opamp -silent
select top cell
gds write fc_opamp.gds
quit -noprompt
