* ================================================================
* SNMR + Iread deck
* ================================================================
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=1

.global vdda vssa b1 b2 w1 w2 nwell pwell

.subckt hc1 in out
xmpu out in vdda nwell #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xmpg b1 w1 out pwell #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xmpd out in vssa pwell #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
.ends hc1

.subckt hc2 in out
xmpu out in vdda nwell #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
xmpg b2 w2 out pwell #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
xmpd out in vssa pwell #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
.ends hc2

vdda vdda 0 DC VDDA
vssa vssa 0 DC VSSA
vbl1 b1 0 DC VBL
vbl2 b2 0 DC VBL
vwl1 w1 0 DC VWL
vwl2 w2 0 DC VWL
vnewll nwell 0 DC VNW
vpewll pwell 0 DC VPW
xhc1 hc1in hc1out hc1
xhc2 hc2in hc2out hc2

vu u 0
.if (are_you_monte==1)
.dc vu '-VOP' VOP 0.01 sweep monte=#MONTE_EVENT#
.else
.dc vu '-VOP' VOP 0.01
.endif

Ehc1nv v1 0 vol='v(hc1out)*sqrt(2)+v(u)'
Ehc2nv v2 0 vol='v(hc2out)*sqrt(2)-v(u)'
Ehc1in hc1in 0 vol='v(u)/sqrt(2)+v(v1)/sqrt(2)'
Ehc2in hc2in 0 vol='-v(u)/sqrt(2)+v(v2)/sqrt(2)'

.measure dc xc1 when v(v1)=v(v2) cross=1
.measure dc xc2 when v(v1)=v(v2) cross=2
.measure dc xc3 when v(v1)=v(v2) cross=3
.measure dc xc4 when v(v1)=v(v2) cross=4
.measure dc xclast when v(v1)=v(v2) cross=last
.measure dc xcount param="xc1==xclast ? 1:xc2==xclast ? 2:xc3==xclast ? 3:xc4==xclast ? 4:5"
.measure dc y1 min par('abs(v(v1,v2))') from='-VOP/sqrt(2)' to=0
.measure dc y2 min par('abs(v(v1,v2))') from=0 to='VOP/sqrt(2)'
.measure dc safnm param="xclast>0? -y1:-y2"
.measure dc snmr1_diagonal max v(v1,v2) from='-VOP/sqrt(2)' to='VOP/3'
.measure dc snmr2_diagonal max v(v2,v1) from='-VOP/3' to='VOP/sqrt(2)'
.measure dc snmr_diagonal param="xc1==xclast ? safnm:min(snmr1_diagonal,snmr2_diagonal)"

.measure dc snmr_iread1 find par('-i(xhc1.xmpg.main)') when v(hc1in)=VOP
.measure dc snmr_iread2 find par('-i(xhc2.xmpg.main)') when v(hc2in)=VOP
.measure dc snmr_iread_mot param='min(snmr_iread1,snmr_iread2)'
.measure dc snmr_iread param='snmr_iread1'
.measure dc delta_iread param='snmr_iread1-snmr_iread2'
.measure dc Vnode_iread1 find v(xhc1.out) when v(hc1in)=VOP
.measure dc Vnode_iread2 find v(xhc2.out) when v(hc2in)=VOP

.end
