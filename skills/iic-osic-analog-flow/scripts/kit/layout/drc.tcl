cd /foss/designs/sky130_fc_opamp/layout
load fc_opamp -silent
select top cell
expand
drc euclidean on
drc style drc(full)
drc check
drc catchup
set n [drc list count total]
puts "DRC_TOTAL $n"
set f [open drc_report.txt w]
foreach {why boxes} [drc listall why] {
    puts "DRC_TYPE [llength $boxes] :: $why"
    puts $f "== [llength $boxes] :: $why"
    foreach b [lrange $boxes 0 7] {
        set um {}
        foreach v $b { lappend um [format %.3f [expr {$v * 0.005}]] }
        puts $f "   $um"
    }
}
close $f
quit -noprompt
