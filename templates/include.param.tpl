* ================================================================
* Common parameters injected into every PrimeSim deck
* ================================================================
.option post=0 measout=0 statfl=1 co=128 measfail=0 ingold=2 gmindc=1e-18 finesim_mcbrief=0 primesim_num_meas_per_line=1000 seed=#SEED#

.temp '(#TEMP#) + (#OFFSET_TEMP#)'
.param VOP='(#VDDA#) + (#OFFSET_VDDA#)'
.param VOPP=VOP

.param PU_W='(#PU_W#)*1n + (#SZOFFSET_PUW#*1n)'
.param PU_L='(#PU_L#)*1n + (#SZOFFSET_PUL#*1n)'
.param PG_W='(#PG_W#)*1n + (#SZOFFSET_PGW#*1n)'
.param PG_L='(#PG_L#)*1n + (#SZOFFSET_PGL#*1n)'
.param PD_W='(#PD_W#)*1n + (#SZOFFSET_PDW#*1n)'
.param PD_L='(#PD_L#)*1n + (#SZOFFSET_PDL#*1n)'

.param TONSKEW='#TONSKEW#*1n'
.param TOPSKEW='#TOPSKEW#*1n'

.param NFIN_PU='#NFIN_PU#'
.param NFIN_PG='#NFIN_PG#'
.param NFIN_PD='#NFIN_PD#'
.param NFIN_RPG='#PGR_NFIN#'
.param NFIN_RPD='#PDR_NFIN#'

.param VTMSKEW_PU1='(#VTMSKEW_PU#) + (#OFFSET_VTMSKEW_PU#)'
.param VTMSKEW_PG1='(#VTMSKEW_PG#) + (#OFFSET_VTMSKEW_PG#)'
.param VTMSKEW_PD1='(#VTMSKEW_PD#) + (#OFFSET_VTMSKEW_PD#)'
.param VTMSKEW_PU2='(#VTMSKEW_PU#) + (#OFFSET_VTMSKEW_PU#)'
.param VTMSKEW_PG2='(#VTMSKEW_PG#) + (#OFFSET_VTMSKEW_PG#)'
.param VTMSKEW_PD2='(#VTMSKEW_PD#) + (#OFFSET_VTMSKEW_PD#)'

.param VTSGSKEW_PU1='(#VTSGSKEW_PU#) + (#OFFSET_VTSGSKEW_PU#)'
.param VTSGSKEW_PG1='(#VTSGSKEW_PG#) + (#OFFSET_VTSGSKEW_PG#)'
.param VTSGSKEW_PD1='(#VTSGSKEW_PD#) + (#OFFSET_VTSGSKEW_PD#)'
.param VTSGSKEW_PU2='(#VTSGSKEW_PU#) + (#OFFSET_VTSGSKEW_PU#)'
.param VTSGSKEW_PG2='(#VTSGSKEW_PG#) + (#OFFSET_VTSGSKEW_PG#)'
.param VTSGSKEW_PD2='(#VTSGSKEW_PD#) + (#OFFSET_VTSGSKEW_PD#)'

.param VTSLSKEW_PU1='(#VTSLSKEW_PU#) + (#OFFSET_VTSLSKEW_PU#)'
.param VTSLSKEW_PG1='(#VTSLSKEW_PG#) + (#OFFSET_VTSLSKEW_PG#)'
.param VTSLSKEW_PD1='(#VTSLSKEW_PD#) + (#OFFSET_VTSLSKEW_PD#)'
.param VTSLSKEW_PU2='(#VTSLSKEW_PU#) + (#OFFSET_VTSLSKEW_PU#)'
.param VTSLSKEW_PG2='(#VTSLSKEW_PG#) + (#OFFSET_VTSLSKEW_PG#)'
.param VTSLSKEW_PD2='(#VTSLSKEW_PD#) + (#OFFSET_VTSLSKEW_PD#)'

.param MOMSKEW_PU1='(#MOMSKEW_PU#) + (#OFFSET_MOMSKEW_PU#)'
.param MOMSKEW_PG1='(#MOMSKEW_PG#) + (#OFFSET_MOMSKEW_PG#)'
.param MOMSKEW_PD1='(#MOMSKEW_PD#) + (#OFFSET_MOMSKEW_PD#)'
.param MOMSKEW_PU2='(#MOMSKEW_PU#) + (#OFFSET_MOMSKEW_PU#)'
.param MOMSKEW_PG2='(#MOMSKEW_PG#) + (#OFFSET_MOMSKEW_PG#)'
.param MOMSKEW_PD2='(#MOMSKEW_PD#) + (#OFFSET_MOMSKEW_PD#)'

.param VDDA='(#VDDA#) + (#OFFSET_VDDA#)'
.param VSSA=#VSSA#
.param VWL='(#VWL#) + (#OFFSET_VDDA#)'
.param VBL='(#VBL#) + (#OFFSET_VDDA#)'
.param VNW='(#VNW#) + (#OFFSET_VDDA#)'
.param VPW=#VPW#

.param CBL='0.2f*256 + 10f'
.param VON='-VOPP'
.param VDLIN='0.05'

* Default Avt controls supplied by the user's existing flow.
.param variableAvt=0
.param puAvt=1.6
.param pgAvt=1.6
.param pdAvt=1.6
.param nAvt_slope=4.4275
.param nAvt_offset=1.6
.param pAvt_slope=3.8085
.param pAvt_offset=1.6

.if (variableAvt==1)
.param VTSLSKEW_PU1='VTMSKEW_PU1*pAvt_slope + pAvt_offset*(#VTSLSKEW_PU#+(#OFFSET_VTSLSKEW_PU#))/puAvt'
.param VTSLSKEW_PG1='VTMSKEW_PG1*nAvt_slope + nAvt_offset*(#VTSLSKEW_PG#+(#OFFSET_VTSLSKEW_PG#))/pgAvt'
.param VTSLSKEW_PD1='VTMSKEW_PD1*nAvt_slope + nAvt_offset*(#VTSLSKEW_PD#+(#OFFSET_VTSLSKEW_PD#))/pdAvt'
.param VTSLSKEW_PU2='VTMSKEW_PU2*pAvt_slope + pAvt_offset*(#VTSLSKEW_PU#+(#OFFSET_VTSLSKEW_PU#))/puAvt'
.param VTSLSKEW_PG2='VTMSKEW_PG2*nAvt_slope + nAvt_offset*(#VTSLSKEW_PG#+(#OFFSET_VTSLSKEW_PG#))/pgAvt'
.param VTSLSKEW_PD2='VTMSKEW_PD2*nAvt_slope + nAvt_offset*(#VTSLSKEW_PD#+(#OFFSET_VTSLSKEW_PD#))/pdAvt'
.endif
