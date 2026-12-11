# sramsim 모드별 생성물 정리 (v1.2.5)

2026-12-11 갱신 (v1.2.5) · 원본 문서: https://claude.ai/artifact/UsB4kAx5xTTT8mYY8EWDaH

## 기준

v1.2.5 코드에서 번들 YAML(`config/sram_compare.yaml`, 모델 2개 × 셀 3개 HD/HC/ULL, dependency 코너 TT)로 `generate_jobs`를 실제 실행한 결과입니다. 괄호 안은 v1.2.4 값입니다.

| 모드 | Job 수 (2모델 × 3셀) | 모델·셀 1조합당 |
| --- | --- | --- |
| all | 906 (936) | 151 (156) |
| device | 234 (312) | 39 (52) |
| margin | 594 (546) | 99 (91) |
| special | 222 (162) | 37 (27) |
| corner\_spec | 792 (792) | 132 (132) |
| corner\_spec\_full\_temp | 3,168 (3,168) | 528 (528) |

여섯 모드를 모두 합치면 run 폴더는 4,074개(4,104)이고, 입력 내용(fingerprint)이 서로 다른 시뮬레이션은 2,628개(2,616)입니다. 나머지 1,446개는 reuse가 중복으로 묶습니다. 공유 파일은 include 49개, deck 266개(264)입니다.

Temp/VOP dependency 점 13개 = 온도 4점(-40/25/125/150 @0.75V) + VOP 10점(@25C) − 겹치는 (25C, 0.75V) 1점.

## 모드별 Job 목록

all/device/margin/special은 아래 표의 job 묶음을 골라 쓰는 구조입니다. 개수는 모델·셀 1조합 기준이고, ●는 그 모드에 포함된다는 뜻입니다. MC는 mc\_events=10000, fixed는 MC 없이 1회입니다.

v1.2.5부터 tr과 snmr\_iread의 fixed dependency 값은 별도 job 없이 **grand dependency job의 첫 번째 MC 샘플**에서 계산합니다. `simulation.dependency_variations`에서 grand를 빼면 예전처럼 fixed job이 다시 생깁니다.

| # | deck | purpose | variation | 코너 | 온도 (C) | VOP (V) | 개수 | all | device | margin | special |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | tr | dependency | global / local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×3 | ● | ● |  |  |
| 2 | tr | fixed\_dependency | grand 첫 샘플로 대체 (job 없음) | TT | Temp/VOP 13점 | Temp/VOP 13점 | 0 |  |  |  |  |
| 3 | tr | dependency (TT/25C/0.75V 점) | global / local / grand | TT | 25 | 0.75 | 3 |  |  |  | ● |
| 4 | snmr\_iread | dependency | global / local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×3 | ● |  | ● |  |
| 5 | snmr\_iread | fixed\_dependency | grand 첫 샘플로 대체 (job 없음) | TT | Temp/VOP 13점 | Temp/VOP 13점 | 0 |  |  |  |  |
| 6 | snmr\_iread | margin\_temp\_low\_v | grand | TT | -40, 25, 125, 150 | 0.675 (=0.75×0.9) | 4 | ● |  | ● | ● |
| 6a | snmr\_iread | worst\_margin\_temp\_low\_v (신규) | grand | SFG | -40, 25, 125, 150 | 0.675 | 4 | ● |  | ● | ● |
| 7 | snmr\_iread | iread\_summary\_nominal | fixed | TT | 25 | 0.75 | 1 | ● |  | ● | ● |
| 8 | snmr\_iread | iread\_summary\_center | fixed | SSG, SFG | -40 | 0.675 | 2 | ● |  | ● | ● |
| 9 | snmr\_iread | iread\_summary\_sigma | local | SSG, SFG | -40 | 0.675 | 2 | ● |  | ● | ● |
| 10 | bwrm | dependency | local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×2 | ● |  | ● |  |
| 11 | bwrm | margin\_temp\_low\_v | local / grand | TT | -40, 25, 125, 150 | 0.675 | 4×2 | ● |  | ● | ● |
| 12 | isb | fixed\_dependency | fixed | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13 | ● |  | ● |  |
| 13 | isb | isb\_summary | fixed | TT, FFPG | 25, 125, 150 | 0.75, 0.825 | 8 | ● |  |  | ● |
| 14 | retention | retention\_special | fixed | TT (25/125/150), FFPG (125/150) | 25, 125, 150 | 0.52 | 5 | ● |  |  | ● |

**corner\_spec / corner\_spec\_full\_temp**는 별도 생성기를 씁니다. 코너 11개(TT, FF, SS, FS, SF, FFG, SSG, FSG, SFG, FFPG, SSPG) 각각에 아래 12개 job을 만듭니다. corner\_spec은 25C 1점, full\_temp는 -40/25/125/150C 4점이고 VOP는 0.75V(retention만 0.52V)입니다. 두 모드의 25C job은 run\_id가 같아서 그대로 공유됩니다.

| deck | variation | 비고 |
| --- | --- | --- |
| tr | fixed, global, local, grand | 4개 |
| snmr\_iread | fixed, global, local, grand | 4개, grand에서 SNMR도 계산 |
| bwrm | grand | 1개 |
| iwrite | fixed | 1개 |
| isb | fixed | 1개 |
| retention | fixed | 1개, 0.52V |

**special에 없는 것:** special은 저전압 온도 job(TT, SFG), Iread summary, isb\_summary, retention, TR special 1점(TT/25C/0.75V의 global/local/grand)만 갖고, 나머지 dependency job은 없습니다. **device는 TR만**, **margin은 TR을 제외한 셀 레벨**입니다. dependency 코너에 TT가 없으면 TR special 1점은 mismatch\_tt job으로 따로 만듭니다.

## 모드별 리포트 파일

all은 `results/<profile>/`, 나머지는 `results/<profile>/modes/<scope>/`에 씁니다. 리포트 종류는 모드보다 "corner\_spec 계열인가 아닌가"로만 갈립니다 (`pipeline.report`).

| 파일 | 만드는 단계 | all / device / margin / special | corner\_spec / full\_temp |
| --- | --- | --- | --- |
| run\_plan.csv | plan | ● | ● |
| raw\_results\_index.csv | collect | ● | ● |
| kpi\_results.csv | collect | ● | ● |
| temperature\_report.csv | report | ● |  |
| vdd\_report.csv | report | ● |  |
| special\_report.csv | report | ● |  |
| kpi\_summary\_report.csv | report | ● |  |
| corner\_spec\_report.csv (wide) | report |  | ● |
| corner\_spec\_long.csv | report |  | ● |
| model\_difference\_ranking.csv | report (review) | ● | ● |
| dependency\_trend\_alerts.csv | report (review) | ● | ● |
| precheck\_report.csv | precheck 명령 시 | ● | ● |
| parse\_diagnostics.csv | diagnose-parse 명령 시 | ● | ● |

- device 모드도 special\_report와 kpi\_summary\_report를 씁니다. 해당 job이 없으므로 행은 비거나 템플릿 행만 남습니다. special 모드의 temperature/vdd 리포트도 마찬가지입니다.
- temperature\_report.csv에는 dependency 행 외에 저전압(0.675V) SNMR/BWRM 행이 TT와 SFG(worst) 코너별로 따로 들어갑니다.
- `analysis_reports.py`의 model\_difference\_rank\_report.csv와 dependency\_anomaly\_report.csv는 어디서도 호출되지 않는 죽은 코드입니다. 실제 출력은 review\_reports.py의 두 파일입니다.

## Job별로 나오는 KPI와 발견 사항

v1.2.5에서 job마다 나오는 KPI입니다. 가짜 측정값을 넣어 `calculate_run_kpis`를 직접 돌려서 확인했습니다. 번호는 위 Job 표의 #입니다.

| # | job | 나오는 KPI (item / category / statistic) |
| --- | --- | --- |
| 1 | tr dependency global, local | Vtsat, Vtlin, Idsat, Idlin × PU/PG/PD, sigma (12개) |
| 1 | tr dependency grand | 위 12개 + TT일 때 Vtmm\_sat/lin, Abeta\_sat/lin + **첫 MC 샘플로 Fixed 27개 (purpose=fixed\_dependency)** |
| 2 | (tr fixed\_dependency) | Vt/Id 4종 + Idoff, Isoff, Iboff, Igoff, Igon × PU/PG/PD, fixed (27개). grand가 없을 때만 별도 job |
| 4 | snmr\_iread dependency global | Iread Global sigma만 (SNMR 없음) |
| 4 | snmr\_iread dependency local | Iread Local sigma, SNMR Local mean |
| 4 | snmr\_iread dependency grand | Iread Grand sigma, SNMR Grand mean, **첫 MC 샘플로 Iread Fixed (purpose=fixed\_dependency)** |
| 6, 6a | snmr\_iread margin\_temp\_low\_v, worst\_margin\_temp\_low\_v (grand) | Iread Grand sigma, SNMR Grand mean |
| 7, 8 | iread\_summary\_nominal, center | Iread\_Fixed (Summary) |
| 9 | iread\_summary\_sigma | Iread\_Sigma → 파생: Iread\_Minus3/6Sigma, CV\_I\_6Sigma, SSG에서 Iread\_Center/LocalSigma/Worst |
| 10, 11 | bwrm dependency, margin\_temp\_low\_v (local, grand) | BWRM Local mean, BWRM Grand mean |
| 11 | (파생) | TT/-40C/0.675V Grand BWRM → special bwrm\_low\_v, TT/125·150C Grand SNMR → special snmr\_low\_v |
| 12 | isb fixed\_dependency | Istby Fixed |
| 13 | isb\_summary | Isb (Summary), FFPG/125·150C/0.825V에서 Leakage\_Worst |
| 14 | retention\_special | Retention (Special) |
| CS | corner\_spec 전부 | Device DC/Variation/Leakage/Mismatch, Iread Fixed + G/L/G 1sigma, SNMR·BWRM Grand mean/1sigma, Iwrite, Istby 성분 7종, Iret 성분 6종 (변경 없음) |

### 검토 사항 상태

1. **해결 (v1.2.5):** BWRM은 corner\_spec 밖에서 KPI가 없었습니다. 지금은 Local/Grand에서 BWRM mean을 계산합니다.
2. **해결 (v1.2.5):** special\_report의 저전압 SNMR/BWRM 행이 비어 있었습니다. 지금은 Grand 값을 씁니다.
3. **변경 (v1.2.5):** dependency SNMR을 Global이 아니라 Local/Grand에서 뽑습니다. 리포트에는 SNMR과 BWRM의 mean만 들어갑니다(sigma는 아직 없음).
4. **미해결:** VOP 부동소수점 오차. 0.75×1.1이 `0.8250000000000001`로 deck에 들어갑니다. YAML에 0.825를 직접 적으면 내용 해시가 달라져 reuse가 놓칩니다.
5. **미해결:** README는 아직 "BWRM Global mean"이라고 설명합니다.
6. **미해결:** 리포트가 모드와 상관없이 쓰여서 device에서도 빈 special/summary 리포트가 생깁니다.
7. **확인 필요 (v1.2.5):** grand 결과 파일의 첫 데이터 행이 variation 없는 nominal이라는 전제입니다. 실제 PrimeSim 출력으로 확인이 필요합니다.

## decks/includes 파일명 제안 (아직 미적용)

파일 내용을 결정하는 값만 이름에 넣고 해시는 빼는 안입니다. 그러면 이름이 같으면 내용도 같고, 이름만 보고 중복을 판단할 수 있습니다.

**지금 이름의 문제**

- deck: `tr__model_A__HD__TT__3f9c1a2b7d4e.in`. variation(mc\_global/fet\_dop\_mm/fet\_geo\_mm)과 MC 여부가 이름에 없어서, 같은 코너의 fixed/global/local/grand deck 4개가 해시로만 구분됩니다.
- include: `include__model_A__HC__fixed__T125C__V0p825__nomc__noseed__0a1f….param`. include 내용에는 MC 정보가 없고 seed는 fixed에도 들어갑니다. 그런데 이름은 처음 만든 job의 variation을 따라가서, MC job이 "fixed\_\_nomc" 파일을 쓰는 등 오해를 부릅니다.

**제안**

| 종류 | 형식 | 예 |
| --- | --- | --- |
| include | `inc__<model>__<cell>__T<온도>C__V<VOP>__seed<seed>.param` | `inc__model_A__HD__T125C__V0p825__seed12345.param` |
| deck (MC) | `<deck>__<model>__<cell>__<corner>__mc<events>__g<global>d<dop>e<geo>.in` | `tr__model_A__HD__TT__mc10000__g1d1e1.in` |
| deck (fixed) | `<deck>__<model>__<cell>__<corner>__fixed__g<global>d<dop>e<geo>.in` | `tr__model_A__HD__FFG__fixed__g1d0e0.in` |

- 이름이 같은데 내용이 다르면(예: YAML의 W/L이나 .lib를 바꾼 경우) 덮어쓰지 않고 `__r2`, `__r3`를 붙입니다.
- reuse 판단은 지금처럼 파일 내용 기준이므로, 이름만 바뀌면 이미 완료된 run을 다시 돌리지 않습니다.
- 선택: VOP/온도를 소수점 10자리로 정리하면 4번 문제가 해결됩니다. 다만 0.825V job들은 include 내용이 바뀌므로 한 번 다시 돌게 됩니다.
