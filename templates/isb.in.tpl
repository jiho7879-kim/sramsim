* ================================================================
* ISB / standby leakage deck
* ================================================================
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=1

.global vdda vssa bitline wordline nwell pwell

.subckt hc1 ivgate node
xmpu node ivgate vdda nwell #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xmw1 bitline wordline node pwell #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xmpd node ivgate vssa pwell #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
.ends hc1

.subckt hc2 ivgate node
xmpu node ivgate vdda nwell #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
xmw1 bitline wordline node pwell #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
xmpd node ivgate vssa pwell #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
.ends hc2

vdda vdda 0 DC VDDA
vssa vssa 0 DC VSSA
vbl bitline 0 DC VBL
vwl wordline 0 DC 0
vnw nwell 0 VNW
vpw pwell 0 VPW

xhc1 node2 node1 hc1
xhc2 node1 node2 hc2
.nodeset v(node1)=0 v(node2)=VOP

.if (are_you_monte==1)
.dc vdda vdda 0 '-vdda/10' monte=#MONTE_EVENT#
.else
.dc vdda vdda 0 '-vdda/10'
.endif

.meas dc idda find i(vdda) when v(vdda)=VOP
.meas dc issa find i(vssa) when v(vdda)=VOP
.meas dc ibitline find i(vbl) when v(vdda)=VOP
.meas dc iwordline find i(vwl) when v(vdda)=VOP
.meas dc inwell find i(vnw) when v(vdda)=VOP
.meas dc ipwell find i(vpw) when v(vdda)=VOP
.meas dc isb param='issa+iwordline+ipwell'
.meas dc isb2 param='idda+ibitline+inwell'

.meas dc idpu find par('i1(xhc1.xmpu.main)+i1(xhc2.xmpu.main)') when v(vdda)=VOP
.meas dc idpg find par('i1(xhc1.xmw1.main)+i1(xhc2.xmw1.main)') when v(vdda)=VOP
.meas dc idpd find par('i1(xhc1.xmpd.main)+i1(xhc2.xmpd.main)') when v(vdda)=VOP
.meas dc igpu find par('i2(xhc1.xmpu.main)+i2(xhc2.xmpu.main)') when v(vdda)=VOP
.meas dc igpg find par('i2(xhc1.xmw1.main)+i2(xhc2.xmw1.main)') when v(vdda)=VOP
.meas dc igpd find par('i2(xhc1.xmpd.main)+i2(xhc2.xmpd.main)') when v(vdda)=VOP
.meas dc ispu find par('i3(xhc1.xmpu.main)+i3(xhc2.xmpu.main)') when v(vdda)=VOP
.meas dc ispg find par('i3(xhc1.xmw1.main)+i3(xhc2.xmw1.main)') when v(vdda)=VOP
.meas dc ispd find par('i3(xhc1.xmpd.main)+i3(xhc2.xmpd.main)') when v(vdda)=VOP
.meas dc ibpu find par('i4(xhc1.xmpu.main)+i4(xhc2.xmpu.main)') when v(vdda)=VOP
.meas dc ibpg find par('i4(xhc1.xmw1.main)+i4(xhc2.xmw1.main)') when v(vdda)=VOP
.meas dc ibpd find par('i4(xhc1.xmpd.main)+i4(xhc2.xmpd.main)') when v(vdda)=VOP

.end
