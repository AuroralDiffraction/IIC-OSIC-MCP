v {xschem version=3.4.8RC file_version=1.2}
G {}
K {}
V {}
S {}
E {}
C {sky130_fd_pr/pfet_01v8.sym} -160 -480 0 0 {name=M7B L=1.0 W=27 nf=3 mult=1 model=pfet_01v8 spiceprefix=X}
N -180 -480 -220 -480 {lab=vcmfb}
C {lab_pin.sym} -220 -480 0 0 {name=l1 sig_type=std_logic lab=vcmfb}
N -140 -510 -90 -510 {lab=vdd}
C {lab_pin.sym} -90 -510 0 1 {name=l2 sig_type=std_logic lab=vdd}
N -140 -450 -90 -450 {lab=ya}
C {lab_pin.sym} -90 -450 0 1 {name=l3 sig_type=std_logic lab=ya}
N -140 -480 -90 -480 {lab=vdd}
C {lab_pin.sym} -90 -480 0 1 {name=l4 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 60 -480 0 0 {name=M7A L=1.5 W=54.0 nf=4 mult=1 model=pfet_01v8 spiceprefix=X}
N 40 -480 0 -480 {lab=vbp}
C {lab_pin.sym} 0 -480 0 0 {name=l5 sig_type=std_logic lab=vbp}
N 80 -510 130 -510 {lab=vdd}
C {lab_pin.sym} 130 -510 0 1 {name=l6 sig_type=std_logic lab=vdd}
N 80 -450 130 -450 {lab=ya}
C {lab_pin.sym} 130 -450 0 1 {name=l7 sig_type=std_logic lab=ya}
N 80 -480 130 -480 {lab=vdd}
C {lab_pin.sym} 130 -480 0 1 {name=l8 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 640 -480 0 1 {name=M8A L=1.5 W=54.0 nf=4 mult=1 model=pfet_01v8 spiceprefix=X}
N 660 -480 700 -480 {lab=vbp}
C {lab_pin.sym} 700 -480 0 1 {name=l9 sig_type=std_logic lab=vbp}
N 620 -510 570 -510 {lab=vdd}
C {lab_pin.sym} 570 -510 0 0 {name=l10 sig_type=std_logic lab=vdd}
N 620 -450 570 -450 {lab=yb}
C {lab_pin.sym} 570 -450 0 0 {name=l11 sig_type=std_logic lab=yb}
N 620 -480 570 -480 {lab=vdd}
C {lab_pin.sym} 570 -480 0 0 {name=l12 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 860 -480 0 1 {name=M8B L=1.0 W=27 nf=3 mult=1 model=pfet_01v8 spiceprefix=X}
N 880 -480 920 -480 {lab=vcmfb}
C {lab_pin.sym} 920 -480 0 1 {name=l13 sig_type=std_logic lab=vcmfb}
N 840 -510 790 -510 {lab=vdd}
C {lab_pin.sym} 790 -510 0 0 {name=l14 sig_type=std_logic lab=vdd}
N 840 -450 790 -450 {lab=yb}
C {lab_pin.sym} 790 -450 0 0 {name=l15 sig_type=std_logic lab=yb}
N 840 -480 790 -480 {lab=vdd}
C {lab_pin.sym} 790 -480 0 0 {name=l16 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 60 -260 0 0 {name=M5 L=1.25 W=105.0 nf=12 mult=1 model=pfet_01v8 spiceprefix=X}
N 40 -260 0 -260 {lab=vbpc}
C {lab_pin.sym} 0 -260 0 0 {name=l17 sig_type=std_logic lab=vbpc}
N 80 -290 130 -290 {lab=ya}
C {lab_pin.sym} 130 -290 0 1 {name=l18 sig_type=std_logic lab=ya}
N 80 -230 130 -230 {lab=outn}
C {lab_pin.sym} 130 -230 0 1 {name=l19 sig_type=std_logic lab=outn}
N 80 -260 130 -260 {lab=vdd}
C {lab_pin.sym} 130 -260 0 1 {name=l20 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 640 -260 0 1 {name=M6 L=1.25 W=105.0 nf=12 mult=1 model=pfet_01v8 spiceprefix=X}
N 660 -260 700 -260 {lab=vbpc}
C {lab_pin.sym} 700 -260 0 1 {name=l21 sig_type=std_logic lab=vbpc}
N 620 -290 570 -290 {lab=yb}
C {lab_pin.sym} 570 -290 0 0 {name=l22 sig_type=std_logic lab=yb}
N 620 -230 570 -230 {lab=outp}
C {lab_pin.sym} 570 -230 0 0 {name=l23 sig_type=std_logic lab=outp}
N 620 -260 570 -260 {lab=vdd}
C {lab_pin.sym} 570 -260 0 0 {name=l24 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/nfet_01v8.sym} 60 -40 0 0 {name=M3 L=1.0 W=28 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 40 -40 0 -40 {lab=vbnc}
C {lab_pin.sym} 0 -40 0 0 {name=l25 sig_type=std_logic lab=vbnc}
N 80 -70 130 -70 {lab=outn}
C {lab_pin.sym} 130 -70 0 1 {name=l26 sig_type=std_logic lab=outn}
N 80 -10 130 -10 {lab=xa}
C {lab_pin.sym} 130 -10 0 1 {name=l27 sig_type=std_logic lab=xa}
N 80 -40 130 -40 {lab=vss}
C {lab_pin.sym} 130 -40 0 1 {name=l28 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 640 -40 0 1 {name=M4 L=1.0 W=28 nf=4 mult=1 model=nfet_01v8 spiceprefix=X}
N 660 -40 700 -40 {lab=vbnc}
C {lab_pin.sym} 700 -40 0 1 {name=l29 sig_type=std_logic lab=vbnc}
N 620 -70 570 -70 {lab=outp}
C {lab_pin.sym} 570 -70 0 0 {name=l30 sig_type=std_logic lab=outp}
N 620 -10 570 -10 {lab=xb}
C {lab_pin.sym} 570 -10 0 0 {name=l31 sig_type=std_logic lab=xb}
N 620 -40 570 -40 {lab=vss}
C {lab_pin.sym} 570 -40 0 0 {name=l32 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 60 180 0 0 {name=M1 L=1.0 W=64 nf=8 mult=1 model=nfet_01v8 spiceprefix=X}
N 40 180 0 180 {lab=inp}
C {lab_pin.sym} 0 180 0 0 {name=l33 sig_type=std_logic lab=inp}
N 80 150 130 150 {lab=xa}
C {lab_pin.sym} 130 150 0 1 {name=l34 sig_type=std_logic lab=xa}
N 80 210 130 210 {lab=tail}
C {lab_pin.sym} 130 210 0 1 {name=l35 sig_type=std_logic lab=tail}
N 80 180 130 180 {lab=vss}
C {lab_pin.sym} 130 180 0 1 {name=l36 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 640 180 0 1 {name=M2 L=1.0 W=64 nf=8 mult=1 model=nfet_01v8 spiceprefix=X}
N 660 180 700 180 {lab=inn}
C {lab_pin.sym} 700 180 0 1 {name=l37 sig_type=std_logic lab=inn}
N 620 150 570 150 {lab=xb}
C {lab_pin.sym} 570 150 0 0 {name=l38 sig_type=std_logic lab=xb}
N 620 210 570 210 {lab=tail}
C {lab_pin.sym} 570 210 0 0 {name=l39 sig_type=std_logic lab=tail}
N 620 180 570 180 {lab=vss}
C {lab_pin.sym} 570 180 0 0 {name=l40 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 350 380 0 1 {name=M0 L=1.0 W=112 nf=14 mult=1 model=nfet_01v8 spiceprefix=X}
N 370 380 410 380 {lab=ibias}
C {lab_pin.sym} 410 380 0 1 {name=l41 sig_type=std_logic lab=ibias}
N 330 350 280 350 {lab=tail}
C {lab_pin.sym} 280 350 0 0 {name=l42 sig_type=std_logic lab=tail}
N 330 410 280 410 {lab=vss}
C {lab_pin.sym} 280 410 0 0 {name=l43 sig_type=std_logic lab=vss}
N 330 380 280 380 {lab=vss}
C {lab_pin.sym} 280 380 0 0 {name=l44 sig_type=std_logic lab=vss}
C {sky130_fd_pr/pfet_01v8.sym} 1260 -260 0 0 {name=MCD1 L=1.0 W=9 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N 1240 -260 1200 -260 {lab=cmd}
C {lab_pin.sym} 1200 -260 0 0 {name=l45 sig_type=std_logic lab=cmd}
N 1280 -290 1330 -290 {lab=vdd}
C {lab_pin.sym} 1330 -290 0 1 {name=l46 sig_type=std_logic lab=vdd}
N 1280 -230 1330 -230 {lab=cmd}
C {lab_pin.sym} 1330 -230 0 1 {name=l47 sig_type=std_logic lab=cmd}
N 1280 -260 1330 -260 {lab=vdd}
C {lab_pin.sym} 1330 -260 0 1 {name=l48 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} 1700 -260 0 1 {name=MCD2 L=1.0 W=9 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N 1720 -260 1760 -260 {lab=vcmfb}
C {lab_pin.sym} 1760 -260 0 1 {name=l49 sig_type=std_logic lab=vcmfb}
N 1680 -290 1630 -290 {lab=vdd}
C {lab_pin.sym} 1630 -290 0 0 {name=l50 sig_type=std_logic lab=vdd}
N 1680 -230 1630 -230 {lab=vcmfb}
C {lab_pin.sym} 1630 -230 0 0 {name=l51 sig_type=std_logic lab=vcmfb}
N 1680 -260 1630 -260 {lab=vdd}
C {lab_pin.sym} 1630 -260 0 0 {name=l52 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/nfet_01v8_lvt.sym} 1180 180 0 0 {name=MC1 L=2.0 W=1.4 nf=1 mult=1 model=nfet_01v8_lvt spiceprefix=X}
N 1160 180 1120 180 {lab=outp}
C {lab_pin.sym} 1120 180 0 0 {name=l53 sig_type=std_logic lab=outp}
N 1200 150 1250 150 {lab=cmd}
C {lab_pin.sym} 1250 150 0 1 {name=l54 sig_type=std_logic lab=cmd}
N 1200 210 1250 210 {lab=cta}
C {lab_pin.sym} 1250 210 0 1 {name=l55 sig_type=std_logic lab=cta}
N 1200 180 1250 180 {lab=vss}
C {lab_pin.sym} 1250 180 0 1 {name=l56 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8_lvt.sym} 1400 180 0 1 {name=MC2 L=2.0 W=1.4 nf=1 mult=1 model=nfet_01v8_lvt spiceprefix=X}
N 1420 180 1460 180 {lab=vocm}
C {lab_pin.sym} 1460 180 0 1 {name=l57 sig_type=std_logic lab=vocm}
N 1380 150 1330 150 {lab=vcmfb}
C {lab_pin.sym} 1330 150 0 0 {name=l58 sig_type=std_logic lab=vcmfb}
N 1380 210 1330 210 {lab=cta}
C {lab_pin.sym} 1330 210 0 0 {name=l59 sig_type=std_logic lab=cta}
N 1380 180 1330 180 {lab=vss}
C {lab_pin.sym} 1330 180 0 0 {name=l60 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8_lvt.sym} 1620 180 0 0 {name=MC4 L=2.0 W=1.4 nf=1 mult=1 model=nfet_01v8_lvt spiceprefix=X}
N 1600 180 1560 180 {lab=vocm}
C {lab_pin.sym} 1560 180 0 0 {name=l61 sig_type=std_logic lab=vocm}
N 1640 150 1690 150 {lab=vcmfb}
C {lab_pin.sym} 1690 150 0 1 {name=l62 sig_type=std_logic lab=vcmfb}
N 1640 210 1690 210 {lab=ctb}
C {lab_pin.sym} 1690 210 0 1 {name=l63 sig_type=std_logic lab=ctb}
N 1640 180 1690 180 {lab=vss}
C {lab_pin.sym} 1690 180 0 1 {name=l64 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8_lvt.sym} 1840 180 0 1 {name=MC3 L=2.0 W=1.4 nf=1 mult=1 model=nfet_01v8_lvt spiceprefix=X}
N 1860 180 1900 180 {lab=outn}
C {lab_pin.sym} 1900 180 0 1 {name=l65 sig_type=std_logic lab=outn}
N 1820 150 1770 150 {lab=cmd}
C {lab_pin.sym} 1770 150 0 0 {name=l66 sig_type=std_logic lab=cmd}
N 1820 210 1770 210 {lab=ctb}
C {lab_pin.sym} 1770 210 0 0 {name=l67 sig_type=std_logic lab=ctb}
N 1820 180 1770 180 {lab=vss}
C {lab_pin.sym} 1770 180 0 0 {name=l68 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 1290 380 0 0 {name=MC0A L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N 1270 380 1230 380 {lab=ibias}
C {lab_pin.sym} 1230 380 0 0 {name=l69 sig_type=std_logic lab=ibias}
N 1310 350 1360 350 {lab=cta}
C {lab_pin.sym} 1360 350 0 1 {name=l70 sig_type=std_logic lab=cta}
N 1310 410 1360 410 {lab=vss}
C {lab_pin.sym} 1360 410 0 1 {name=l71 sig_type=std_logic lab=vss}
N 1310 380 1360 380 {lab=vss}
C {lab_pin.sym} 1360 380 0 1 {name=l72 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} 1730 380 0 0 {name=MC0B L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N 1710 380 1670 380 {lab=ibias}
C {lab_pin.sym} 1670 380 0 0 {name=l73 sig_type=std_logic lab=ibias}
N 1750 350 1800 350 {lab=ctb}
C {lab_pin.sym} 1800 350 0 1 {name=l74 sig_type=std_logic lab=ctb}
N 1750 410 1800 410 {lab=vss}
C {lab_pin.sym} 1800 410 0 1 {name=l75 sig_type=std_logic lab=vss}
N 1750 380 1800 380 {lab=vss}
C {lab_pin.sym} 1800 380 0 1 {name=l76 sig_type=std_logic lab=vss}
C {sky130_fd_pr/pfet_01v8.sym} -1100 -480 0 0 {name=MB3 L=1.5 W=13.5 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -1120 -480 -1160 -480 {lab=vbp}
C {lab_pin.sym} -1160 -480 0 0 {name=l77 sig_type=std_logic lab=vbp}
N -1080 -510 -1030 -510 {lab=vdd}
C {lab_pin.sym} -1030 -510 0 1 {name=l78 sig_type=std_logic lab=vdd}
N -1080 -450 -1030 -450 {lab=vbp}
C {lab_pin.sym} -1030 -450 0 1 {name=l79 sig_type=std_logic lab=vbp}
N -1080 -480 -1030 -480 {lab=vdd}
C {lab_pin.sym} -1030 -480 0 1 {name=l80 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -820 -480 0 0 {name=MB5 L=1.3 W=1 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -840 -480 -880 -480 {lab=vbpc}
C {lab_pin.sym} -880 -480 0 0 {name=l81 sig_type=std_logic lab=vbpc}
N -800 -510 -750 -510 {lab=vdd}
C {lab_pin.sym} -750 -510 0 1 {name=l82 sig_type=std_logic lab=vdd}
N -800 -450 -750 -450 {lab=vbpc}
C {lab_pin.sym} -750 -450 0 1 {name=l83 sig_type=std_logic lab=vbpc}
N -800 -480 -750 -480 {lab=vdd}
C {lab_pin.sym} -750 -480 0 1 {name=l84 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/pfet_01v8.sym} -540 -480 0 0 {name=MB6 L=1.5 W=13.5 nf=1 mult=1 model=pfet_01v8 spiceprefix=X}
N -560 -480 -600 -480 {lab=vbp}
C {lab_pin.sym} -600 -480 0 0 {name=l85 sig_type=std_logic lab=vbp}
N -520 -510 -470 -510 {lab=vdd}
C {lab_pin.sym} -470 -510 0 1 {name=l86 sig_type=std_logic lab=vdd}
N -520 -450 -470 -450 {lab=vbnc}
C {lab_pin.sym} -470 -450 0 1 {name=l87 sig_type=std_logic lab=vbnc}
N -520 -480 -470 -480 {lab=vdd}
C {lab_pin.sym} -470 -480 0 1 {name=l88 sig_type=std_logic lab=vdd}
C {sky130_fd_pr/nfet_01v8.sym} -1100 380 0 0 {name=MB1 L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -1120 380 -1160 380 {lab=ibias}
C {lab_pin.sym} -1160 380 0 0 {name=l89 sig_type=std_logic lab=ibias}
N -1080 350 -1030 350 {lab=ibias}
C {lab_pin.sym} -1030 350 0 1 {name=l90 sig_type=std_logic lab=ibias}
N -1080 410 -1030 410 {lab=vss}
C {lab_pin.sym} -1030 410 0 1 {name=l91 sig_type=std_logic lab=vss}
N -1080 380 -1030 380 {lab=vss}
C {lab_pin.sym} -1030 380 0 1 {name=l92 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -820 380 0 0 {name=MB2 L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -840 380 -880 380 {lab=ibias}
C {lab_pin.sym} -880 380 0 0 {name=l93 sig_type=std_logic lab=ibias}
N -800 350 -750 350 {lab=vbp}
C {lab_pin.sym} -750 350 0 1 {name=l94 sig_type=std_logic lab=vbp}
N -800 410 -750 410 {lab=vss}
C {lab_pin.sym} -750 410 0 1 {name=l95 sig_type=std_logic lab=vss}
N -800 380 -750 380 {lab=vss}
C {lab_pin.sym} -750 380 0 1 {name=l96 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -540 380 0 0 {name=MB4 L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -560 380 -600 380 {lab=ibias}
C {lab_pin.sym} -600 380 0 0 {name=l97 sig_type=std_logic lab=ibias}
N -520 350 -470 350 {lab=vbpc}
C {lab_pin.sym} -470 350 0 1 {name=l98 sig_type=std_logic lab=vbpc}
N -520 410 -470 410 {lab=vss}
C {lab_pin.sym} -470 410 0 1 {name=l99 sig_type=std_logic lab=vss}
N -520 380 -470 380 {lab=vss}
C {lab_pin.sym} -470 380 0 1 {name=l100 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -540 40 0 0 {name=MB7 L=1.0 W=16 nf=2 mult=1 model=nfet_01v8 spiceprefix=X}
N -560 40 -600 40 {lab=vbnc}
C {lab_pin.sym} -600 40 0 0 {name=l101 sig_type=std_logic lab=vbnc}
N -520 10 -470 10 {lab=vbnc}
C {lab_pin.sym} -470 10 0 1 {name=l102 sig_type=std_logic lab=vbnc}
N -520 70 -470 70 {lab=nb7}
C {lab_pin.sym} -470 70 0 1 {name=l103 sig_type=std_logic lab=nb7}
N -520 40 -470 40 {lab=vss}
C {lab_pin.sym} -470 40 0 1 {name=l104 sig_type=std_logic lab=vss}
C {sky130_fd_pr/nfet_01v8.sym} -540 210 0 0 {name=MB8 L=1.0 W=8 nf=1 mult=1 model=nfet_01v8 spiceprefix=X}
N -560 210 -600 210 {lab=nb7}
C {lab_pin.sym} -600 210 0 0 {name=l105 sig_type=std_logic lab=nb7}
N -520 180 -470 180 {lab=nb7}
C {lab_pin.sym} -470 180 0 1 {name=l106 sig_type=std_logic lab=nb7}
N -520 240 -470 240 {lab=vss}
C {lab_pin.sym} -470 240 0 1 {name=l107 sig_type=std_logic lab=vss}
N -520 210 -470 210 {lab=vss}
C {lab_pin.sym} -470 210 0 1 {name=l108 sig_type=std_logic lab=vss}
C {ipin.sym} -1100 -760 0 0 {name=p1 lab=inp}
C {ipin.sym} -1100 -720 0 0 {name=p2 lab=inn}
C {ipin.sym} -1100 -680 0 0 {name=p3 lab=vocm}
C {ipin.sym} -1100 -640 0 0 {name=p4 lab=ibias}
C {opin.sym} -880 -760 0 0 {name=p5 lab=outp}
C {opin.sym} -880 -720 0 0 {name=p6 lab=outn}
C {iopin.sym} -880 -680 0 0 {name=p7 lab=vdd}
C {iopin.sym} -880 -640 0 0 {name=p8 lab=vss}
T {Fully differential telescopic-cascode OTA with CMFB (sky130A, VDD = 1.8 V, Iref = 10 uA)} -1100 -880 0 0 0.6 0.6 {}
T {Bias network} -1060 -600 0 0 0.5 0.5 {}
T {Telescopic core} 160 -620 0 0 0.5 0.5 {}
T {CMFB: two LVT sense pairs, MCD2 drives M7B/M8B} 1140 -620 0 0 0.5 0.5 {}
