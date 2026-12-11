* ================================================================
* RETENTION current deck
* Bias is based on the ISB deck, except BL/BLB are independent
* floating nodes (no voltage sources are connected to them).
* ================================================================
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=1

.global vdda vssa wordline nwell pwell

.subckt hc1 ivgate node bl
xmpu node ivgate vdda nwell #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xmw1 bl wordline node pwell #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xmpd node ivgate vssa pwell #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
.ends hc1

.subckt hc2 ivgate node blb
xmpu node ivgate vdda nwell #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
xmw1 blb wordline node pwell #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
xmpd node ivgate vssa pwell #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
.ends hc2

vdda vdda 0 DC VDDA
vssa vssa 0 DC VSSA
vwl wordline 0 DC 0
vnw nwell 0 VNW
vpw pwell 0 VPW

* BL and BLB are intentionally left floating.
xhc1 node2 node1 bl hc1
xhc2 node1 node2 blb hc2
.nodeset v(node1)=0 v(node2)=VOP

.if (are_you_monte==1)
.dc vdda vdda 0 '-vdda/10' monte=#MONTE_EVENT#
.else
.dc vdda vdda 0 '-vdda/10'
.endif

.meas dc idda find i(vdda) when v(vdda)=VOP
.meas dc issa find i(vssa) when v(vdda)=VOP
.meas dc iwordline find i(vwl) when v(vdda)=VOP
.meas dc inwell find i(vnw) when v(vdda)=VOP
.meas dc ipwell find i(vpw) when v(vdda)=VOP

* Supply-side retention current; no bitline-source current exists because BL/BLB float.
.meas dc retention param='issa+iwordline+ipwell'
.meas dc retention2 param='idda+inwell'

* Debug/validation observables for the retained cell state.
.meas dc retention_node1 find v(node1) when v(vdda)=VOP
.meas dc retention_node2 find v(node2) when v(vdda)=VOP

.end
