* ================================================================
* TR comparison deck: Vtsat / Vtlin / Idsat / Idlin + pair mismatch
* Cleaned from the supplied characterization deck to keep only KPI paths.
* ================================================================
.param are_you_monte=#ARE_YOU_MONTE#

.prot
.lib "/#SPICE_LIB#" #CORNER#
.unprot

.param PU_deltal='#TR_DELTAL_PU_NM#*1n'
.param PG_deltal='#TR_DELTAL_PG_NM#*1n'
.param PD_deltal='#TR_DELTAL_PD_NM#*1n'
.param deltaw=0
.param mc_global=#GLOBAL# fet_dop_mm=#LOCAL_RDF# fet_geo_mm=#LOCAL_GEO#
.param gwells=0 gstis=0 pre_layout_sw=4
.param ivt_n=100n
.param ivt_p=-100n

* ---------------- PU pair ----------------
xm31   d6   g1 s b #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xm31_2 d6_2 g1 s b #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
xm32   d7   g1 s b #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xm33   d8   g1 s b #SPICE_MODEL_PU2# nfin=NFIN_PU L='PU_L'
* Fixed-current devices
xm341  dpu1 gpu1 spu1 bpu1 #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'
xm342  dpu2 gpu2 spu2 bpu2 #SPICE_MODEL_PU1# nfin=NFIN_PU L='PU_L'

* ---------------- PG pair ----------------
xm21   d1   g s b #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xm21_2 d1_2 g s b #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
xm22   d2   g s b #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xm23   d3   g s b #SPICE_MODEL_PG2# nfin=NFIN_PG L='PG_L'
* Fixed-current devices
xm241  dwl1 gwl1 swl1 bwl1 #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'
xm242  dwl2 gwl2 swl2 bwl2 #SPICE_MODEL_PG1# nfin=NFIN_PG L='PG_L'

* ---------------- PD pair ----------------
xm11   d1d   g s b #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
xm11_2 d1d_2 g s b #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
xm12   d2d   g s b #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
xm13   d3d   g s b #SPICE_MODEL_PD2# nfin=NFIN_PD L='PD_L'
* Fixed-current devices
xm141  dpd1 gpd1 spd1 bpd1 #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'
xm142  dpd2 gpd2 spd2 bpd2 #SPICE_MODEL_PD1# nfin=NFIN_PD L='PD_L'

* ---------------- Bias ----------------
vds1   d1   0 VDLIN
vds1_2 d1_2 0 VDLIN
vds2   d2   0 VOPP
vds3   d3   0 VOPP

vds6   d6   0 '-VDLIN'
vds6_2 d6_2 0 '-VDLIN'
vds7   d7   0 VON
vds8   d8   0 VON

vds1d   d1d   0 VDLIN
vds1d_2 d1d_2 0 VDLIN
vds2d   d2d   0 VOPP
vds3d   d3d   0 VOPP

* Fixed Ioff/Igon terminal biases
vdpu1 dpu1 0 'VON'
vdpu2 dpu2 0 0
vdwl1 dwl1 0 'VOPP'
vdwl2 dwl2 0 0
vdpd1 dpd1 0 'VOPP'
vdpd2 dpd2 0 0

vgpu1 gpu1 0 0
vgwl1 gwl1 0 0
vgpd1 gpd1 0 0
vgpu2 gpu2 0 'VON'
vgwl2 gwl2 0 'VOPP'
vgpd2 gpd2 0 'VOPP'

vspu1 spu1 0 '-VSSA'
vspu2 spu2 0 '-VSSA'
vswl1 swl1 0 VSSA
vswl2 swl2 0 VSSA
vspd1 spd1 0 VSSA
vspd2 spd2 0 VSSA

vbpu1 bpu1 0 0
vbpu2 bpu2 0 0
vbwl1 bwl1 0 0
vbwl2 bwl2 0 0
vbpd1 bpd1 0 0
vbpd2 bpd2 0 0

vbs b 0 0
vss s 0 VSSA
vu u 0

.if (are_you_monte==1)
.dc vu '-0.1' 'VOPP*1.1' 0.01 sweep monte=#MONTE_EVENT#
.else
.dc vu '-0.1' 'VOPP+1' 0.01
.endif

E1 g 0 vol='v(u)'
E2 g1 0 vol='-v(u)'

* ================================================================
* PU measures
* ================================================================
.measure dc vtlin1_pu find par('v(g1)') when par('-i(vds6)')='(sgn(VON)>0?ivt_n:ivt_p)*(PU_W-deltaW)/(PU_L-PU_deltaL)'
.measure dc vtlin2_pu find par('v(g1)') when par('-i(vds6_2)')='(sgn(VON)>0?ivt_n:ivt_p)*(PU_W-deltaW)/(PU_L-PU_deltaL)'
.measure dc vtsat1_pu find par('v(g1)') when par('-i(vds7)')='(sgn(VON)>0?ivt_n:ivt_p)*(PU_W-deltaW)/(PU_L-PU_deltaL)'
.measure dc vtsat2_pu find par('v(g1)') when par('-i(vds8)')='(sgn(VON)>0?ivt_n:ivt_p)*(PU_W-deltaW)/(PU_L-PU_deltaL)'
.measure dc sdt_pu param='vtsat1_pu-vtsat2_pu'
.measure dc sdtlin_pu param='vtlin1_pu-vtlin2_pu'

.measure dc idsat_pu find par('-i(vds7)') when v(g1)='VON'
.measure dc idsat2_pu find par('-i(vds8)') when v(g1)='VON'
.measure dc delta_idsat_pu param='idsat_pu-idsat2_pu'
.measure dc ratio_idsat_pu param='2*(idsat_pu-idsat2_pu)/(idsat_pu+idsat2_pu)'

.measure dc idlin_pu find par('-i(vds6)') when v(g1)='VON'
.measure dc idlin2_pu find par('-i(vds6_2)') when v(g1)='VON'
.measure dc delta_idlin_pu param='idlin_pu-idlin2_pu'
.measure dc ratio_idlin_pu param='2*(idlin_pu-idlin2_pu)/(idlin_pu+idlin2_pu)'

* Fixed terminal-current KPIs
.measure dc idoff_pu find i(vdpu1) when v(u)=0
.measure dc igoff_pu find par('i(vgpu1)') when v(u)=0
.measure dc isoff_pu find par('i(vspu1)') when v(u)=0
.measure dc iboff_pu find par('i(vbpu1)') when v(u)=0
.measure dc igon_pu  find i(vgpu2) when v(u)=0

* ================================================================
* PG measures
* ================================================================
.measure dc vtlin1_pg find par('v(g)') when par('-i(vds1)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PG_W-deltaW)/(PG_L-PG_deltaL)'
.measure dc vtlin2_pg find par('v(g)') when par('-i(vds1_2)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PG_W-deltaW)/(PG_L-PG_deltaL)'
.measure dc vtsat1_pg find par('v(g)') when par('-i(vds2)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PG_W-deltaW)/(PG_L-PG_deltaL)'
.measure dc vtsat2_pg find par('v(g)') when par('-i(vds3)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PG_W-deltaW)/(PG_L-PG_deltaL)'
.measure dc sdt_pg param='vtsat1_pg-vtsat2_pg'
.measure dc sdtlin_pg param='vtlin1_pg-vtlin2_pg'

.measure dc idsat_pg find par('-i(vds2)') when v(g)='VOPP'
.measure dc idsat2_pg find par('-i(vds3)') when v(g)='VOPP'
.measure dc delta_idsat_pg param='idsat_pg-idsat2_pg'
.measure dc ratio_idsat_pg param='2*(idsat_pg-idsat2_pg)/(idsat_pg+idsat2_pg)'

.measure dc idlin_pg find par('-i(vds1)') when v(g)='VOPP'
.measure dc idlin2_pg find par('-i(vds1_2)') when v(g)='VOPP'
.measure dc delta_idlin_pg param='idlin_pg-idlin2_pg'
.measure dc ratio_idlin_pg param='2*(idlin_pg-idlin2_pg)/(idlin_pg+idlin2_pg)'

* Fixed terminal-current KPIs
.measure dc idoff_pg find i(vdwl1) when v(u)=0
.measure dc igoff_pg find i(vgwl1) when v(u)=0
.measure dc isoff_pg find i(vswl1) when v(u)=0
.measure dc iboff_pg find i(vbwl1) when v(u)=0
.measure dc igon_pg  find i(vgwl2) when v(u)=0

* ================================================================
* PD measures
* ================================================================
.measure dc vtlin1_pd find par('v(g)') when par('-i(vds1d)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PD_W-deltaW)/(PD_L-PD_deltaL)'
.measure dc vtlin2_pd find par('v(g)') when par('-i(vds1d_2)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PD_W-deltaW)/(PD_L-PD_deltaL)'
.measure dc vtsat1_pd find par('v(g)') when par('-i(vds2d)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PD_W-deltaW)/(PD_L-PD_deltaL)'
.measure dc vtsat2_pd find par('v(g)') when par('-i(vds3d)')='(sgn(VOPP)>0?ivt_n:ivt_p)*(PD_W-deltaW)/(PD_L-PD_deltaL)'
.measure dc sdt_pd param='vtsat1_pd-vtsat2_pd'
.measure dc sdtlin_pd param='vtlin1_pd-vtlin2_pd'

* idsat_pd was missing from the supplied excerpt; defined symmetrically here.
.measure dc idsat_pd find par('-i(vds2d)') when v(g)='VOPP'
.measure dc idsat2_pd find par('-i(vds3d)') when v(g)='VOPP'
.measure dc delta_idsat_pd param='idsat_pd-idsat2_pd'
.measure dc ratio_idsat_pd param='2*(idsat_pd-idsat2_pd)/(idsat_pd+idsat2_pd)'

.measure dc idlin_pd find par('-i(vds1d)') when v(g)='VOPP'
.measure dc idlin2_pd find par('-i(vds1d_2)') when v(g)='VOPP'
.measure dc delta_idlin_pd param='idlin_pd-idlin2_pd'
.measure dc ratio_idlin_pd param='2*(idlin_pd-idlin2_pd)/(idlin_pd+idlin2_pd)'

* Fixed terminal-current KPIs
.measure dc idoff_pd find i(vdpd1) when v(u)=0
.measure dc igoff_pd find i(vgpd1) when v(u)=0
.measure dc isoff_pd find i(vspd1) when v(u)=0
.measure dc iboff_pd find i(vbpd1) when v(u)=0
.measure dc igon_pd  find i(vgpd2) when v(u)=0

.end
