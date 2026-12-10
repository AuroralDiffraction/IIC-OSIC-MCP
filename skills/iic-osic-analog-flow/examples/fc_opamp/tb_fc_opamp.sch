v {xschem version=3.4.8RC file_version=1.2}
G {}
K {}
V {}
S {}
E {}
C {fc_opamp.sym} 0 0 0 0 {name=xop}
C {lab_pin.sym} 0 -100 0 1 {name=t81 sig_type=std_logic lab=vdd}
C {lab_pin.sym} 0 100 0 1 {name=t82 sig_type=std_logic lab=vss}
C {lab_pin.sym} -140 -40 0 0 {name=t83 sig_type=std_logic lab=inp}
C {lab_pin.sym} -140 40 0 0 {name=t84 sig_type=std_logic lab=inn}
C {lab_pin.sym} 140 0 0 1 {name=t85 sig_type=std_logic lab=out}
C {lab_pin.sym} -60 100 0 0 {name=t86 sig_type=std_logic lab=ibias}
C {vsource.sym} -400 -300 0 0 {name=Vdd value=1.8}
C {lab_pin.sym} -400 -330 0 1 {name=t87 sig_type=std_logic lab=vdd}
C {lab_pin.sym} -400 -270 0 1 {name=t88 sig_type=std_logic lab=0}
C {vsource.sym} -300 -300 0 0 {name=Vss value=0}
C {lab_pin.sym} -300 -330 0 1 {name=t89 sig_type=std_logic lab=vss}
C {lab_pin.sym} -300 -270 0 1 {name=t90 sig_type=std_logic lab=0}
C {isource.sym} -200 -300 0 0 {name=Iref value=10u}
C {lab_pin.sym} -200 -330 0 1 {name=t91 sig_type=std_logic lab=vdd}
C {lab_pin.sym} -200 -270 0 1 {name=t92 sig_type=std_logic lab=ibias}
C {vsource.sym} -400 250 0 0 {name=Vcm value=1.1}
C {lab_pin.sym} -400 220 0 1 {name=t93 sig_type=std_logic lab=cm}
C {lab_pin.sym} -400 280 0 1 {name=t94 sig_type=std_logic lab=0}
C {vsource.sym} -300 250 0 0 {name=Vin value="dc 0 ac 1"}
C {lab_pin.sym} -300 220 0 1 {name=t95 sig_type=std_logic lab=inp}
C {lab_pin.sym} -300 280 0 1 {name=t96 sig_type=std_logic lab=cm}
C {ind.sym} 300 -200 0 0 {name=Lfb value=1G m=1}
C {lab_pin.sym} 300 -230 0 1 {name=t97 sig_type=std_logic lab=out}
C {lab_pin.sym} 300 -170 0 1 {name=t98 sig_type=std_logic lab=inn}
C {capa.sym} 300 200 0 0 {name=Cfb value=10 m=1}
C {lab_pin.sym} 300 170 0 1 {name=t99 sig_type=std_logic lab=inn}
C {lab_pin.sym} 300 230 0 1 {name=t100 sig_type=std_logic lab=0}
C {capa.sym} 400 200 0 0 {name=CL value=2p m=1}
C {lab_pin.sym} 400 170 0 1 {name=t101 sig_type=std_logic lab=out}
C {lab_pin.sym} 400 230 0 1 {name=t102 sig_type=std_logic lab=0}
C {code_shown.sym} -450 420 0 0 {name=SIM only_toplevel=false value="
.lib $::SKYWATER_MODELS/sky130.lib.spice tt
.param temp=27
.control
save all
op
ac dec 40 1 10G
let gdb = vdb(out)
let ph = 180/pi*cph(out)
meas ac a0 find gdb at=10
meas ac gbw when gdb=0 fall=1
meas ac phgbw find ph when gdb=0 fall=1
let pm = 180 + phgbw
print pm
write tb_fc_opamp.raw
.endc
"}
T {Open-loop AC testbench: DC loop closed through Lfb, AC loop opened by Cfb} -450 -460 0 0 0.45 0.45 {}
