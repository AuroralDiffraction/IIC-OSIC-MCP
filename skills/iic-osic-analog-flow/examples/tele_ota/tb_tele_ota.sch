v {xschem version=3.4.8RC file_version=1.2}
G {}
K {}
V {}
S {}
E {}
C {tele_ota.sym} 0 0 0 0 {name=xop}
C {lab_pin.sym} 0 -100 0 1 {name=t109 sig_type=std_logic lab=vdd}
C {lab_pin.sym} 0 100 0 1 {name=t110 sig_type=std_logic lab=vss}
C {lab_pin.sym} -140 -40 0 0 {name=t111 sig_type=std_logic lab=inp}
C {lab_pin.sym} -140 40 0 0 {name=t112 sig_type=std_logic lab=inn}
C {lab_pin.sym} 140 -40 0 1 {name=t113 sig_type=std_logic lab=outp}
C {lab_pin.sym} 140 40 0 1 {name=t114 sig_type=std_logic lab=outn}
C {lab_pin.sym} 60 100 0 1 {name=t115 sig_type=std_logic lab=vocm}
C {lab_pin.sym} -60 100 0 0 {name=t116 sig_type=std_logic lab=ibias}
C {vsource.sym} -500 -300 0 0 {name=Vdd value=1.8}
C {lab_pin.sym} -500 -330 0 1 {name=t117 sig_type=std_logic lab=vdd}
C {lab_pin.sym} -500 -270 0 1 {name=t118 sig_type=std_logic lab=0}
C {vsource.sym} -400 -300 0 0 {name=Vss value=0}
C {lab_pin.sym} -400 -330 0 1 {name=t119 sig_type=std_logic lab=vss}
C {lab_pin.sym} -400 -270 0 1 {name=t120 sig_type=std_logic lab=0}
C {isource.sym} -300 -300 0 0 {name=Iref value=10u}
C {lab_pin.sym} -300 -330 0 1 {name=t121 sig_type=std_logic lab=vdd}
C {lab_pin.sym} -300 -270 0 1 {name=t122 sig_type=std_logic lab=ibias}
C {vsource.sym} -200 -300 0 0 {name=Vocm value=1.0}
C {lab_pin.sym} -200 -330 0 1 {name=t123 sig_type=std_logic lab=vocm}
C {lab_pin.sym} -200 -270 0 1 {name=t124 sig_type=std_logic lab=0}
C {capa.sym} 350 -200 0 0 {name=CLp value=2p m=1}
C {lab_pin.sym} 350 -230 0 1 {name=t125 sig_type=std_logic lab=outp}
C {lab_pin.sym} 350 -170 0 1 {name=t126 sig_type=std_logic lab=0}
C {capa.sym} 450 -200 0 0 {name=CLn value=2p m=1}
C {lab_pin.sym} 450 -230 0 1 {name=t127 sig_type=std_logic lab=outn}
C {lab_pin.sym} 450 -170 0 1 {name=t128 sig_type=std_logic lab=0}
C {code_shown.sym} -520 200 0 0 {name=SIM only_toplevel=false value="
.lib $::SKYWATER_MODELS/sky130.lib.spice tt
.param temp=27
* DC servo: input = vd - LPF(vod), tau = 1e10 s (DC loop closed, AC loop open)
Vcmi cmi 0 0.9
Ep inp cmi vx 0 0.5
En inn cmi vx 0 -0.5
Vd vx vfb dc 0 ac 1
Efb fbe 0 outn outp 1
Rfb fbe vfb 1e9
Cfb vfb 0 10
.control
save all
op
ac dec 40 1 10G
let vo = v(outp)-v(outn)
let gdb = db(vo)
let ph = 180/pi*cph(vo)
meas ac a0 find gdb at=10
meas ac gbw when gdb=0 fall=1
meas ac phgbw find ph when gdb=0 fall=1
let pm = 180 + phgbw
print pm
write tb_tele_ota.raw
.endc
"}
T {Open-loop differential AC: DC servo closes the loop at DC only; CMFB sets the output CM} -520 -460 0 0 0.45 0.45 {}
