* ================================================================
* BWRM deck - both write directions in the SAME Monte Carlo event
* bwrm_min is directly emitted, eliminating .alter result merging.
* ================================================================
.option runlvl=5
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=1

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

* Direction 1: Q=0, QB=VOP, sweep BL1 down.
xhc1a q1 qb1 b1a w1a hc1
xhc2a qb1 q1 b2a w2a hc2
vwl1a w1a 0 DC VWL
vwl2a w2a 0 DC VWL
Vb1a b1a 0 PWL (0n VBL 1u VBL 2.5u '-0.5*VBL' 3u '-0.5*VBL')
Vb2a b2a 0 PWL (0n VBL 3u VBL)
.ic v(q1)=0 v(qb1)=VOP

* Direction 2: Q=VOP, QB=0, sweep BL2 down.
xhc1b q2 qb2 b1b w1b hc1
xhc2b qb2 q2 b2b w2b hc2
vwl1b w1b 0 DC VWL
vwl2b w2b 0 DC VWL
Vb1b b1b 0 PWL (0n VBL 3u VBL)
Vb2b b2b 0 PWL (0n VBL 1u VBL 2.5u '-0.5*VBL' 3u '-0.5*VBL')
.ic v(q2)=VOP v(qb2)=0

.if (are_you_monte==1)
.tran 0.01u 3u sweep monte=#MONTE_EVENT#
.else
.tran 0.01u 3u
.endif

.measure tran vbitb1_t when v(qb1,q1)=0
.measure tran bwrm_1 find v(b1a) at=vbitb1_t
.measure tran vbit1_t when v(q2,qb2)=0
.measure tran bwrm_2 find v(b2b) at=vbit1_t
.measure tran bwrm_min param='min(bwrm_1,bwrm_2)'

.end
