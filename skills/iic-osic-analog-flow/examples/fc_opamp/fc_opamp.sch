v {xschem version=3.4.8RC file_version=1.2}
G {}
K {}
V {}
S {}
E {}
C {sky130_fd_pr/pfet_01v8.sym} 0 -300 0 0 {name=M3 L=1.5 W=108.0 nf=9 mult=1 model=pfet_01v8 spiceprefix=X}
N -20 -300 -60 -300 {lab=vbp}
C {lab_pin.sym} -60 -300 0 0 {name=l1 sig_type=std_logic lab=vbp}
N 20 -330 70 -330 {lab=vdd}
C {lab_pin.sym} 70 -330 0 1 {name=l2 sig_type=std_logic lab=vdd}
N 20 -270 70 -270 {lab=fa}
C {lab_pin.sym} 70 -270 0 1 {name=l3 sig_type=std_logic lab=fa}
N 20 -300 70 -300 {lab=vdd}
C {lab_pin.sym} 70 -300 0 1 {name=l4 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 700 -300 0 1 {name=M4 L=1.5 W=108.0 nf=9 mult=1 model=pfet_01v8 spiceprefix=X}
N 720 -300 760 -300 {lab=vbp}
C {lab_pin.sym} 760 -300 0 1 {name=l5 sig_type=std_logic lab=vbp}
N 680 -330 630 -330 {lab=vdd}
C {lab_pin.sym} 630 -330 0 0 {name=l6 sig_type=std_logic lab=vdd}
N 680 -270 630 -270 {lab=fb}
C {lab_pin.sym} 630 -270 0 0 {name=l7 sig_type=std_logic lab=fb}
N 680 -300 630 -300 {lab=vdd}
C {lab_pin.sym} 630 -300 0 0 {name=l8 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 0 -120 0 0 {name=M5 L=1.0 W=80.0 nf=10 mult=1 model=pfet_01v8 spiceprefix=X}
N -20 -120 -60 -120 {lab=vbpc}
C {lab_pin.sym} -60 -120 0 0 {name=l9 sig_type=std_logic lab=vbpc}
N 20 -150 70 -150 {lab=fa}
C {lab_pin.sym} 70 -150 0 1 {name=l10 sig_type=std_logic lab=fa}
N 20 -90 70 -90 {lab=vmir}
C {lab_pin.sym} 70 -90 0 1 {name=l11 sig_type=std_logic lab=vmir}
N 20 -120 70 -120 {lab=vdd}
C {lab_pin.sym} 70 -120 0 1 {name=l12 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 700 -120 0 1 {name=M6 L=1.0 W=80.0 nf=10 mult=1 model=pfet_01v8 spiceprefix=X}
N 720 -120 760 -120 {lab=vbpc}
C {lab_pin.sym} 760 -120 0 1 {name=l13 sig_type=std_logic lab=vbpc}
N 680 -150 630 -150 {lab=fb}
C {lab_pin.sym} 630 -150 0 0 {name=l14 sig_type=std_logic lab=fb}
N 680 -90 630 -90 {lab=out}
C {lab_pin.sym} 630 -90 0 0 {name=l15 sig_type=std_logic lab=out}
N 680 -120 630 -120 {lab=vdd}
C {lab_pin.sym} 630 -120 0 0 {name=l16 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/nfet_01v8.sym} 0 120 0 0 {name=M7 L=1.0 W=20.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N -20 120 -60 120 {lab=vbnc}
C {lab_pin.sym} -60 120 0 0 {name=l17 sig_type=std_logic lab=vbnc}
N 20 90 70 90 {lab=vmir}
C {lab_pin.sym} 70 90 0 1 {name=l18 sig_type=std_logic lab=vmir}
N 20 150 70 150 {lab=na}
C {lab_pin.sym} 70 150 0 1 {name=l19 sig_type=std_logic lab=na}
N 20 120 70 120 {lab=vss}
C {lab_pin.sym} 70 120 0 1 {name=l20 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 700 120 0 1 {name=M8 L=1.0 W=20.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 720 120 760 120 {lab=vbnc}
C {lab_pin.sym} 760 120 0 1 {name=l21 sig_type=std_logic lab=vbnc}
N 680 90 630 90 {lab=out}
C {lab_pin.sym} 630 90 0 0 {name=l22 sig_type=std_logic lab=out}
N 680 150 630 150 {lab=nb}
C {lab_pin.sym} 630 150 0 0 {name=l23 sig_type=std_logic lab=nb}
N 680 120 630 120 {lab=vss}
C {lab_pin.sym} 630 120 0 0 {name=l24 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 0 300 0 0 {name=M9 L=1.0 W=20.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N -20 300 -60 300 {lab=vmir}
C {lab_pin.sym} -60 300 0 0 {name=l25 sig_type=std_logic lab=vmir}
N 20 270 70 270 {lab=na}
C {lab_pin.sym} 70 270 0 1 {name=l26 sig_type=std_logic lab=na}
N 20 330 70 330 {lab=vss}
C {lab_pin.sym} 70 330 0 1 {name=l27 sig_type=std_logic lab=vss}
N 20 300 70 300 {lab=vss}
C {lab_pin.sym} 70 300 0 1 {name=l28 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 700 300 0 1 {name=M10 L=1.0 W=20.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 720 300 760 300 {lab=vmir}
C {lab_pin.sym} 760 300 0 1 {name=l29 sig_type=std_logic lab=vmir}
N 680 270 630 270 {lab=nb}
C {lab_pin.sym} 630 270 0 0 {name=l30 sig_type=std_logic lab=nb}
N 680 330 630 330 {lab=vss}
C {lab_pin.sym} 630 330 0 0 {name=l31 sig_type=std_logic lab=vss}
N 680 300 630 300 {lab=vss}
C {lab_pin.sym} 630 300 0 0 {name=l32 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 230 0 0 0 {name=M1 L=1.0 W=32.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 210 0 170 0 {lab=inp}
C {lab_pin.sym} 170 0 0 0 {name=l33 sig_type=std_logic lab=inp}
N 250 -30 300 -30 {lab=fa}
C {lab_pin.sym} 300 -30 0 1 {name=l34 sig_type=std_logic lab=fa}
N 250 30 300 30 {lab=tail}
C {lab_pin.sym} 300 30 0 1 {name=l35 sig_type=std_logic lab=tail}
N 250 0 300 0 {lab=vss}
C {lab_pin.sym} 300 0 0 1 {name=l36 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 470 0 0 1 {name=M2 L=1.0 W=32.0 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 490 0 530 0 {lab=inn}
C {lab_pin.sym} 530 0 0 1 {name=l37 sig_type=std_logic lab=inn}
N 450 -30 400 -30 {lab=fb}
C {lab_pin.sym} 400 -30 0 0 {name=l38 sig_type=std_logic lab=fb}
N 450 30 400 30 {lab=tail}
C {lab_pin.sym} 400 30 0 0 {name=l39 sig_type=std_logic lab=tail}
N 450 0 400 0 {lab=vss}
C {lab_pin.sym} 400 0 0 0 {name=l40 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 350 200 0 1 {name=M0 L=1.0 W=32.0 nf=8 mult=1 model=nfet_01v8 spiceprefix=X}
N 370 200 410 200 {lab=ibias}
C {lab_pin.sym} 410 200 0 1 {name=l41 sig_type=std_logic lab=ibias}
N 330 170 280 170 {lab=tail}
C {lab_pin.sym} 280 170 0 0 {name=l42 sig_type=std_logic lab=tail}
N 330 230 280 230 {lab=vss}
C {lab_pin.sym} 280 230 0 0 {name=l43 sig_type=std_logic lab=vss}
N 330 200 280 200 {lab=vss}
C {lab_pin.sym} 280 200 0 0 {name=l44 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -1180 260 0 0 {name=MB1 L=1.0 W=4.0 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -1200 260 -1240 260 {lab=ibias}
C {lab_pin.sym} -1240 260 0 0 {name=l45 sig_type=std_logic lab=ibias}
N -1160 230 -1110 230 {lab=ibias}
C {lab_pin.sym} -1110 230 0 1 {name=l46 sig_type=std_logic lab=ibias}
N -1160 290 -1110 290 {lab=vss}
C {lab_pin.sym} -1110 290 0 1 {name=l47 sig_type=std_logic lab=vss}
N -1160 260 -1110 260 {lab=vss}
C {lab_pin.sym} -1110 260 0 1 {name=l48 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -900 260 0 0 {name=MB2 L=1.0 W=4.0 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -920 260 -960 260 {lab=ibias}
C {lab_pin.sym} -960 260 0 0 {name=l49 sig_type=std_logic lab=ibias}
N -880 230 -830 230 {lab=vbp}
C {lab_pin.sym} -830 230 0 1 {name=l50 sig_type=std_logic lab=vbp}
N -880 290 -830 290 {lab=vss}
C {lab_pin.sym} -830 290 0 1 {name=l51 sig_type=std_logic lab=vss}
N -880 260 -830 260 {lab=vss}
C {lab_pin.sym} -830 260 0 1 {name=l52 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -620 260 0 0 {name=MB4 L=1.0 W=4.0 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -640 260 -680 260 {lab=ibias}
C {lab_pin.sym} -680 260 0 0 {name=l53 sig_type=std_logic lab=ibias}
N -600 230 -550 230 {lab=vbpc}
C {lab_pin.sym} -550 230 0 1 {name=l54 sig_type=std_logic lab=vbpc}
N -600 290 -550 290 {lab=vss}
C {lab_pin.sym} -550 290 0 1 {name=l55 sig_type=std_logic lab=vss}
N -600 260 -550 260 {lab=vss}
C {lab_pin.sym} -550 260 0 1 {name=l56 sig_type=std_logic lab=vss}
C {sky130_fd_pr/pfet_01v8.sym} -900 -300 0 0 {name=MB3 L=1.5 W=12.0 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -920 -300 -960 -300 {lab=vbp}
C {lab_pin.sym} -960 -300 0 0 {name=l57 sig_type=std_logic lab=vbp}
N -880 -330 -830 -330 {lab=vdd}
C {lab_pin.sym} -830 -330 0 1 {name=l58 sig_type=std_logic lab=vdd}
N -880 -270 -830 -270 {lab=pb1}
C {lab_pin.sym} -830 -270 0 1 {name=l59 sig_type=std_logic lab=pb1}
N -880 -300 -830 -300 {lab=vdd}
C {lab_pin.sym} -830 -300 0 1 {name=l60 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -900 -120 0 0 {name=MB3C L=1.0 W=16.0 nf=2 mult=1 model=pfet_01v8 spiceprefix=X}
N -920 -120 -960 -120 {lab=vbpc}
C {lab_pin.sym} -960 -120 0 0 {name=l61 sig_type=std_logic lab=vbpc}
N -880 -150 -830 -150 {lab=pb1}
C {lab_pin.sym} -830 -150 0 1 {name=l62 sig_type=std_logic lab=pb1}
N -880 -90 -830 -90 {lab=vbp}
C {lab_pin.sym} -830 -90 0 1 {name=l63 sig_type=std_logic lab=vbp}
N -880 -120 -830 -120 {lab=vdd}
C {lab_pin.sym} -830 -120 0 1 {name=l64 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -620 -300 0 0 {name=MB5 L=1.25 W=1 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -640 -300 -680 -300 {lab=vbpc}
C {lab_pin.sym} -680 -300 0 0 {name=l65 sig_type=std_logic lab=vbpc}
N -600 -330 -550 -330 {lab=vdd}
C {lab_pin.sym} -550 -330 0 1 {name=l66 sig_type=std_logic lab=vdd}
N -600 -270 -550 -270 {lab=vbpc}
C {lab_pin.sym} -550 -270 0 1 {name=l67 sig_type=std_logic lab=vbpc}
N -600 -300 -550 -300 {lab=vdd}
C {lab_pin.sym} -550 -300 0 1 {name=l68 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -340 -300 0 0 {name=MB6 L=1.5 W=12.0 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -360 -300 -400 -300 {lab=vbp}
C {lab_pin.sym} -400 -300 0 0 {name=l69 sig_type=std_logic lab=vbp}
N -320 -330 -270 -330 {lab=vdd}
C {lab_pin.sym} -270 -330 0 1 {name=l70 sig_type=std_logic lab=vdd}
N -320 -270 -270 -270 {lab=pb2}
C {lab_pin.sym} -270 -270 0 1 {name=l71 sig_type=std_logic lab=pb2}
N -320 -300 -270 -300 {lab=vdd}
C {lab_pin.sym} -270 -300 0 1 {name=l72 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -340 -120 0 0 {name=MB6C L=1.0 W=16.0 nf=2 mult=1 model=pfet_01v8 spiceprefix=X}
N -360 -120 -400 -120 {lab=vbpc}
C {lab_pin.sym} -400 -120 0 0 {name=l73 sig_type=std_logic lab=vbpc}
N -320 -150 -270 -150 {lab=pb2}
C {lab_pin.sym} -270 -150 0 1 {name=l74 sig_type=std_logic lab=pb2}
N -320 -90 -270 -90 {lab=vbnc}
C {lab_pin.sym} -270 -90 0 1 {name=l75 sig_type=std_logic lab=vbnc}
N -320 -120 -270 -120 {lab=vdd}
C {lab_pin.sym} -270 -120 0 1 {name=l76 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/nfet_01v8.sym} -340 260 0 0 {name=MB7 L=3 W=1 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -360 260 -400 260 {lab=vbnc}
C {lab_pin.sym} -400 260 0 0 {name=l77 sig_type=std_logic lab=vbnc}
N -320 230 -270 230 {lab=vbnc}
C {lab_pin.sym} -270 230 0 1 {name=l78 sig_type=std_logic lab=vbnc}
N -320 290 -270 290 {lab=vss}
C {lab_pin.sym} -270 290 0 1 {name=l79 sig_type=std_logic lab=vss}
N -320 260 -270 260 {lab=vss}
C {lab_pin.sym} -270 260 0 1 {name=l80 sig_type=std_logic lab=vss}
C {ipin.sym} -1180 -520 0 0 {name=p1 lab=inp}
C {ipin.sym} -1180 -480 0 0 {name=p2 lab=inn}
C {ipin.sym} -1180 -440 0 0 {name=p3 lab=ibias}
C {opin.sym} -980 -520 0 0 {name=p4 lab=out}
C {iopin.sym} -980 -480 0 0 {name=p5 lab=vdd}
C {iopin.sym} -980 -440 0 0 {name=p6 lab=vss}
T {Single-stage folded-cascode op amp (sky130A, VDD = 1.8 V, Iref = 10 uA)} -1180 -620 0 0 0.6 0.6 {}
T {Bias network} -1100 -400 0 0 0.5 0.5 {}
T {Folded-cascode core} 120 -400 0 0 0.5 0.5 {}
