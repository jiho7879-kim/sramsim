* Iwrite fixed-corner deck: two write directions evaluated in one DC run
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=1
.option seed=#SEED#

.global vdda vssa nwell pwell

.subckt hc1 in out bl wl
xmpu out in vdda nwell #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xmpg bl wl out pwell #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xmpd out in vssa pwell #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
.ends hc1

.subckt hc2 in out bl wl
xmpu out in vdda nwell #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
xmpg bl wl out pwell #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
xmpd out in vssa pwell #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
.ends hc2

vdda vdda 0 DC VDDA
vssa vssa 0 DC VSSA
vnewll nwell 0 DC VNW
vpewll pwell 0 DC VPW

* Direction 1: BL=VBL, BLB=0
vbl1a b1a 0 DC VBL
vbl2a b2a 0 0
vwl1a w1a 0 DC VWL
vwl2a w2a 0 DC VWL
xhc1a hc1in_a hc1out_a b1a w1a hc1
xhc2a hc2in_a hc2out_a b2a w2a hc2

* Direction 2: BL=0, BLB=VBL
vbl1b b1b 0 0
vbl2b b2b 0 DC VBL
vwl1b w1b 0 DC VWL
vwl2b w2b 0 DC VWL
xhc1b hc1in_b hc1out_b b1b w1b hc1
xhc2b hc2in_b hc2out_b b2b w2b hc2

vu u 0
.if (are_you_monte==1)
.dc vu '-VOP' VOP 0.01 sweep monte=#MONTE_EVENT#
.else
.dc vu '-VOP' VOP 0.01
.endif

* Butterfly transform for direction 1
Ehc1nv_a v1a 0 vol='v(hc1out_a)*sqrt(2)+v(u)'
Ehc2nv_a v2a 0 vol='v(hc2out_a)*sqrt(2)-v(u)'
Ehc1in_a hc1in_a 0 vol='v(u)/sqrt(2)+v(v1a)/sqrt(2)'
Ehc2in_a hc2in_a 0 vol='-v(u)/sqrt(2)+v(v2a)/sqrt(2)'

* Butterfly transform for direction 2
Ehc1nv_b v1b 0 vol='v(hc1out_b)*sqrt(2)+v(u)'
Ehc2nv_b v2b 0 vol='v(hc2out_b)*sqrt(2)-v(u)'
Ehc1in_b hc1in_b 0 vol='v(u)/sqrt(2)+v(v1b)/sqrt(2)'
Ehc2in_b hc2in_b 0 vol='-v(u)/sqrt(2)+v(v2b)/sqrt(2)'

.measure dc snmw1_v0 find v(v1a,v2a) at=0
.measure dc snmw1_vm1 min v(v1a,v2a) from='VOP*0.1' to='VOP'
.measure dc snmw1_vm5 min v(v1a,v2a) from='VOP*0.5' to='VOP'
.measure dc snmw1_diagonal param='snmw1_vm1<snmw1_v0 ? snmw1_vm1:snmw1_vm5'
.measure dc snmw1_iwrite find i(xhc2a.xmpg.main) when v(hc2in_a)=0

.measure dc snmw2_v0 find v(v2b,v1b) at=0
.measure dc snmw2_vm1 min v(v2b,v1b) from='-VOP*0.1' to='-VOP'
.measure dc snmw2_vm5 min v(v2b,v1b) from='-VOP*0.5' to='-VOP'
.measure dc snmw2_diagonal param='snmw2_vm1<snmw2_v0 ? snmw2_vm1:snmw2_vm5'
.measure dc snmw2_iwrite find i(xhc1b.xmpg.main) when v(hc1in_b)=0

* Representative cell write current = weaker of the two directions by magnitude.
.measure dc iwrite_min param='min(abs(snmw1_iwrite),abs(snmw2_iwrite))'
.end
