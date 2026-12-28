# sramsim 모드별 생성물 정리 (v1.2.10)

2026-12-28 갱신 (v1.2.15) · 원본 문서: https://claude.ai/artifact/UsB4kAx5xTTT8mYY8EWDaH

## 기준

v1.2.10 코드에서 번들 YAML(`config/sram_compare.yaml`, 모델 2개 × 셀 3개 HD/HC/ULL, dependency 코너 TT)로 `generate_jobs`를 실제 실행한 결과입니다. 괄호 안은 v1.2.9 값입니다. v1.2.10에서 저전압 SNMR에 Local job이 생겨 all/margin/special이 모델·셀당 8개씩 늘었습니다.

| 모드 | Job 수 (2모델 × 3셀) | 모델·셀 1조합당 |
| --- | --- | --- |
| all | 1,032 (984) | 172 (164) |
| device | 234 (234) | 39 (39) |
| margin | 720 (672) | 120 (112) |
| special | 354 (306) | 59 (51) |
| corner\_spec | 660 (660) | 110 (110) |
| corner\_spec\_full\_temp | 2,640 (2,640) | 440 (440) |

여섯 모드를 모두 합치면 run 폴더는 3,678개(3,630)이고, 입력 내용(fingerprint)이 서로 다른 시뮬레이션은 2,368개(2,336)입니다. 나머지 1,310개는 reuse가 중복으로 묶습니다.

v1.2.9부터는 **한 번의 실행 안에서도** 입력이 같은 job을 한 번만 제출합니다. 예를 들어 all에서 `isb fixed_dependency`와 `isb_summary`의 TT/25·125·150C/0.75V는 덱이 같아서, 1,032개 중 18개(모델·셀당 3개)는 제출하지 않고 대표 job의 결과를 씁니다. 그래서 all의 실제 제출 수는 1,014개입니다. `matrix` 미리보기에서는 `SAME_BATCH_DUPLICATE`로 표시되고, `--force`로 실행하면 묶지 않고 전부 제출합니다. 공유 파일은 v1.2.6부터 모델·셀·조건별 이름을 쓰기 때문에 include 136개, deck 804개입니다. 번들 YAML은 셀과 모델의 geometry가 모두 같은 placeholder라서, 이전에는 내용 해시로 더 적은 수(49개, 266개)로 합쳐졌던 것입니다.

v1.2.15부터 같은 모드를 다시 돌리면 **결과가 없는 job만** 제출합니다. CLI 메뉴와 GUI는 결과 있음, 실행 중, 결과 없음 개수를 보여주고 없는 것만 제출할지, 전부 다시 실행할지 묻습니다. 결과가 있는지는 파일 내용으로 판단합니다(MC는 avg/std 요약 행이 있거나 샘플이 mc\_events만큼 있어야 하고, fixed는 데이터 행이 1개 있어야 함). LSF에서 아직 실행 중인 job은 `--force`여도 다시 제출하지 않습니다. 일부 job이 kill되면 나머지를 끝까지 완료로 기록한 뒤 실패한 job 목록을 보여주고, 이때 리포트는 갱신하지 않습니다.

Temp/VOP dependency 점 13개 = 온도 4점(-40/25/125/150 @0.75V) + VOP 10점(@25C) − 겹치는 (25C, 0.75V) 1점.

## 모드별 Job 목록

all/device/margin/special은 아래 표의 job 묶음을 골라 쓰는 구조입니다. 개수는 모델·셀 1조합 기준이고, ●는 그 모드에 포함된다는 뜻입니다. MC는 mc\_events=10000, fixed는 MC 없이 1회입니다.

v1.2.5부터 tr과 snmr\_iread의 fixed dependency 값은 별도 job 없이 **grand dependency job의 첫 번째 MC 샘플**에서 계산합니다. `simulation.dependency_variations`에서 grand를 빼면 예전처럼 fixed job이 다시 생깁니다.

v1.2.9부터 Iread summary의 fixed 값(#7 nominal, #8 center)도 **같은 모드 안에 같은 조건의 snmr\_iread grand job이 있으면** 그 첫 MC 샘플에서 계산하고 fixed job은 만들지 않습니다. G 코너(SSG/SFG)도 첫 샘플이 fixed와 같다는 것을 확인했습니다(2026-12-11).

| # | deck | purpose | variation | 코너 | 온도 (C) | VOP (V) | 개수 | all | device | margin | special |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | tr | dependency | global / local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×3 | ● | ● |  |  |
| 2 | tr | fixed\_dependency | grand 첫 샘플로 대체 (job 없음) | TT | Temp/VOP 13점 | Temp/VOP 13점 | 0 |  |  |  |  |
| 3 | tr | dependency (TT/25C/0.75V 점) | global / local / grand | TT | 25 | 0.75 | 3 |  |  |  | ● |
| 4 | snmr\_iread | dependency | global / local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×3 | ● |  | ● |  |
| 5 | snmr\_iread | fixed\_dependency | grand 첫 샘플로 대체 (job 없음) | TT | Temp/VOP 13점 | Temp/VOP 13점 | 0 |  |  |  |  |
| 6 | snmr\_iread | margin\_temp\_low\_v | local / grand | TT | -40, 25, 125, 150 | 0.675 (=0.75×0.9) | 4×2 | ● |  | ● | ● |
| 6a | snmr\_iread | worst\_margin\_temp\_low\_v | grand (FSG·SSG·SFG), local (FSG만) | FSG (SNMR), SSG·SFG (Iread) | -40, 25, 125, 150 | 0.675 | 4×3 + 4 | ● |  | ● | ● |
| 7 | snmr\_iread | iread\_summary\_nominal | fixed | TT | 25 | 0.75 | 1 | #4 grand 첫 샘플 |  | #4 grand 첫 샘플 | ● |
| 8 | snmr\_iread | iread\_summary\_center | grand 첫 샘플로 대체 (job 없음) | SSG, SFG | -40 | 0.675 | 0 | #6a |  | #6a | #6a |
| 9 | snmr\_iread | iread\_summary\_sigma | local | SSG, SFG | -40 | 0.675 | 2 | ● |  | ● | ● |
| 10 | bwrm | dependency | local / grand | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13×2 | ● |  | ● |  |
| 11 | bwrm | margin\_temp\_low\_v | local / grand | TT | -40, 25, 125, 150 | 0.675 | 4×2 | ● |  | ● | ● |
| 11a | bwrm | worst\_margin\_temp\_low\_v | local / grand | SFG | -40, 25, 125, 150 | 0.675 | 4×2 | ● |  | ● | ● |
| 12 | isb | fixed\_dependency | fixed | TT | Temp/VOP 13점 | Temp/VOP 13점 | 13 | ● |  | ● |  |
| 13 | isb | isb\_summary | fixed | TT, FFPG | 25, 125, 150 | 0.75, 0.825 | 8 | ● |  |  | ● |
| 14 | retention | retention\_special | fixed | TT (25/125/150), FFPG (125/150) | 25, 125, 150 | 0.52 | 5 | ● |  |  | ● |

**corner\_spec / corner\_spec\_full\_temp**는 별도 생성기를 씁니다. 코너 11개(TT, FF, SS, FS, SF, FFG, SSG, FSG, SFG, FFPG, SSPG) 각각에 아래 10개 job을 만듭니다(v1.2.8까지 12개). corner\_spec은 25C 1점, full\_temp는 -40/25/125/150C 4점이고 VOP는 0.75V(retention만 0.52V)입니다. 두 모드의 25C job은 run\_id가 같아서 그대로 공유됩니다.

| deck | variation | 비고 |
| --- | --- | --- |
| tr | global, local, grand | 3개. Fixed(Device DC, Leakage)는 grand 첫 샘플 (v1.2.9) |
| snmr\_iread | global, local, grand | 3개. grand에서 SNMR과 Iread Fixed(첫 샘플)도 계산 (v1.2.9) |
| bwrm | grand | 1개 |
| iwrite | fixed | 1개 |
| isb | fixed | 1개 |
| retention | fixed | 1개, 0.52V |

**special에 없는 것:** special은 저전압 온도 job(TT, 그리고 worst 코너 FSG/SSG/SFG), Iread summary, isb\_summary, retention, TR special 1점(TT/25C/0.75V의 global/local/grand)만 갖고, 나머지 dependency job은 없습니다. **device는 TR만**, **margin은 TR을 제외한 셀 레벨**입니다. dependency 코너에 TT가 없으면 TR special 1점은 mismatch\_tt job으로 따로 만듭니다.

## 모드별 리포트 파일

v1.2.7부터 모든 모드가 `results/<profile>/<mode>/`에 씁니다(all도 `results/<profile>/all/`). 이전 버전은 all만 `results/<profile>/`에, 나머지는 `results/<profile>/modes/<mode>/`에 썼습니다. 예전 위치의 kpi\_results.csv는 옮기지 않고, History import에서 계속 읽을 수 있습니다. 보관본은 `results/<profile>/<mode>/_archive/<시각>/`에 쌓입니다. 리포트 종류는 corner\_spec 계열인지 아닌지로만 갈립니다(`pipeline.report`).

v1.2.8부터 모드 폴더 안을 용도별로 나눕니다. 리포트는 그 모드에 해당 job이 있을 때만 만듭니다(● = 생성).

| 파일 (`results/<profile>/<mode>/` 기준) | 이전 이름 | all | device | margin | special | corner\_spec(·full\_temp) |
| --- | --- | --- | --- | --- | --- | --- |
| kpi\_results.csv | (같음) | ● | ● | ● | ● | ● |
| reports/dependency\_temperature.csv | temperature\_report.csv | ● | ● | ● | ● (저전압 행) |  |
| reports/dependency\_vdd.csv | vdd\_report.csv | ● | ● | ● |  |  |
| reports/special\_points.csv | special\_report.csv | ● |  | ● | ● |  |
| reports/kpi\_summary.csv | kpi\_summary\_report.csv | ● |  | ● | ● |  |
| reports/corner\_spec\_wide.csv | corner\_spec\_report.csv |  |  |  |  | ● |
| reports/corner\_spec\_long.csv | corner\_spec\_long.csv |  |  |  |  | ● |
| review/model\_gap\_ranking.csv | model\_difference\_ranking.csv | ● | ● | ● | ● | ● |
| review/trend\_alerts.csv | dependency\_trend\_alerts.csv | ● | ● | ● | ● | ● |
| diagnostics/run\_plan.csv | run\_plan.csv | ● | ● | ● | ● | ● |
| diagnostics/parse\_index.csv | raw\_results\_index.csv | ● | ● | ● | ● | ● |
| diagnostics/precheck.csv | precheck\_report.csv | precheck 시 | precheck 시 | precheck 시 | precheck 시 | precheck 시 |
| diagnostics/parse\_diagnostics.csv | parse\_diagnostics.csv | diagnose-parse 시 | diagnose-parse 시 | diagnose-parse 시 | diagnose-parse 시 | diagnose-parse 시 |

- temperature/vdd 리포트는 dependency job이 두 개 이상의 온도(또는 VOP) 점에 있을 때만 만듭니다. special은 TR이 25C/0.75V 한 점뿐이라 vdd 리포트가 없고, temperature 리포트에는 저전압 SNMR/BWRM 행만 들어갑니다.
- temperature 리포트에는 dependency 행 외에 저전압(0.675V) SNMR/BWRM 행이 TT와 worst 코너별로 따로 들어갑니다.
- 이전 버전이 만든 파일은 옮기거나 지우지 않습니다.
- 호출되지 않던 `analysis_reports.py`(model\_difference\_rank\_report.csv, dependency\_anomaly\_report.csv)는 v1.2.10에서 지웠습니다. 같은 역할은 review/의 두 파일이 합니다.
- precheck 요약 텍스트도 v1.2.10부터 `diagnostics/precheck_summary.txt`에 씁니다.

### precheck 확인 항목 (v1.2.10 추가분)

| 항목 | 결과 |
| --- | --- |
| Library corners | 모델별 .lib 파일에 `.lib <코너>` 섹션이 job에서 쓰는 코너마다 있는지 확인. 없으면 ERROR. .lib 파일을 읽을 수 없으면 건너뜀 |
| Leftover REPLACE\_ values | YAML 어디든 `REPLACE_`로 시작하는 값이 남아 있으면 ERROR (기존 미설정 항목 검사에서 이미 잡은 것은 제외) |
| Monte Carlo / Variation names | job의 variation(global/local/grand)이 YAML `variation`에 정의돼 있지 않으면 ERROR |
| Settings for unconfigured cells (v1.2.11) | cells에 없는 셀의 셀별 설정(retention cell\_vop, cv\_i capacitance\_ff, models.\<key>.cell\_overrides)은 무시하고 WARN으로 목록만 표시. 그 안의 REPLACE\_ 값은 Leftover ERROR에서 제외. 오타(예: UL) 확인용 |

v1.2.11부터 cells에는 셀을 1개든 여러 개든 원하는 조합(HD만, HD+HC 등)으로 넣을 수 있고, 모든 모드가 넣은 셀만 돌립니다. ULL 전용 retention 전압(cell\_vop ULL 0.50V)은 ULL이 cells에 있을 때만 쓰입니다. 이전에는 ULL을 빼면 설정 로드에서 `cell_vop references unknown cell: ULL` 에러가 났습니다.

## Grand median 옵션 (v1.2.12, v1.2.13 수정)

모든 모드에 거는 옵션입니다. 모델에서 fixed 코너와 MC 분포 사이에 skew가 있을 때 씁니다. **TT 코너는 지금처럼 fixed**로 두고, **TT 외 코너는 fixed job(MC=1)을 Grand MC로 돌려 Fixed 값을 Grand MC median**으로 씁니다. sigma용 Global/Local job은 그대로입니다.

- 결과 폴더: `results/<profile>/<mode>_grand_median/` (예: `corner_spec_grand_median`). 기존 모드 결과와 섞이지 않습니다.
- 실행 방법: CLI `--scope <mode>_grand_median` 또는 `--scope <mode> --grand-median`. 대화형 메뉴 13번에서 모드를 고르고, GUI는 Jobs 탭의 **Grand median** 체크박스를 씁니다. Plot Explorer의 Results Scope에도 `+ Grand median` 항목이 있습니다.
- fixed로 둘 코너: YAML `grand_median.fixed_corners` (기본 `[TT]`).
- job 구성: 조건과 purpose는 원래 모드와 같습니다. TT 외 코너의 fixed job만 variation이 grand로 바뀝니다(mc\_events는 기본값). 이미 있던 Grand MC job은 run\_id가 같아서 일반 모드 결과를 그대로 재사용합니다.
- Fixed 값: TT는 일반 모드와 같습니다(fixed job, 또는 Grand 첫 샘플). TT 외 코너는 Grand MC median이고, 기존 Grand job에서 나오던 Fixed(Device DC/Leakage, Iread, SSG/SFG Iread center 등)도 median으로 바뀝니다. PrimeSim `med` 행이 있으면 그 값을, 없으면 전체 샘플을 한 번 읽어 median을 계산하고 parse cache에 저장합니다. kpi\_results.csv의 item, category, statistic은 그대로이고 `source_measure`가 `@mc_median`으로 끝납니다. Iread\_Center, Iread −Nσ, CV/I 같은 파생값도 median 기준입니다.
- skew 리포트: `reports/grand_median_skew.csv`. median을 쓴 Fixed 값마다 `fixed_first_sample`(Grand 첫 샘플, fixed와 같음), `grand_median`, `skew_median_minus_fixed`, `skew_pct`(= skew / |fixed| × 100)를 남깁니다. TT 행은 없습니다.
- v1.2.13 수정: v1.2.12는 TT까지 Grand로 바꿨고, PrimeSim 출력에 median 행이 없으면 median 값이 비어 kpi\_summary 등 리포트에서 빠졌습니다.

| 모드 | job 수 (원래 모드와 같음) | 남는 fixed job (TT) | 새로 도는 시뮬레이션 |
| --- | --- | --- | --- |
| all\_grand\_median | 1,032 | 114 | 42 (FFPG isb 30, FFPG retention 12) |
| device\_grand\_median | 234 | 0 | 0 |
| margin\_grand\_median | 720 | 78 | 0 |
| special\_grand\_median | 354 | 42 | 42 (FFPG isb 30, FFPG retention 12) |
| corner\_spec\_grand\_median | 660 | 18 | 180 (iwrite, isb, retention 각 60) |
| corner\_spec\_full\_temp\_grand\_median | 2,640 | 72 | 720 (iwrite, isb, retention 각 240) |

번들 YAML 기준입니다(dependency 코너 TT뿐이라 all/margin의 dependency는 일반 모드와 같은 job). 새로 도는 수는 일반 6개 모드에 없는 run\_id 수입니다. 한 번의 실행 안에서 입력이 같은 job은 v1.2.9 규칙대로 한 번만 제출됩니다.

## Job별로 나오는 KPI와 발견 사항

v1.2.6에서 job마다 나오는 KPI입니다. 가짜 측정값을 넣어 `calculate_run_kpis`를 직접 돌려서 확인했습니다. 번호는 위 Job 표의 #입니다.

| # | job | 나오는 KPI (item / category / statistic) |
| --- | --- | --- |
| 1 | tr dependency global, local | Vtsat, Vtlin, Idsat, Idlin × PU/PG/PD, sigma (12개) |
| 1 | tr dependency grand | 위 12개 + TT일 때 Vtmm\_sat/lin, Abeta\_sat/lin + **첫 MC 샘플로 Fixed 27개 (purpose=fixed\_dependency)** |
| 2 | (tr fixed\_dependency) | Vt/Id 4종 + Idoff, Isoff, Iboff, Igoff, Igon × PU/PG/PD, fixed (27개). grand가 없을 때만 별도 job |
| 4 | snmr\_iread dependency global | Iread Global sigma |
| 4 | snmr\_iread dependency local | Iread Local sigma, **SNMR Local sigma** |
| 4 | snmr\_iread dependency grand | Iread Grand sigma, **SNMR Grand mean**, 첫 MC 샘플로 Iread Fixed (purpose=fixed\_dependency) |
| 6 | snmr\_iread margin\_temp\_low\_v (TT) | grand: Iread Grand sigma, SNMR Grand mean. **local: Iread Local sigma, SNMR Local sigma (v1.2.10)** |
| 6a | snmr\_iread worst\_margin\_temp\_low\_v | FSG grand: SNMR Grand mean만. **FSG local: SNMR Local sigma만 (v1.2.10)**. SSG, SFG grand: Iread Grand sigma만 |
| 7 | iread\_summary\_nominal (special 단독일 때만 job) | Iread\_Fixed (Summary) |
| 4, 6a | snmr\_iread grand가 #7/#8 조건(TT/25C/0.75V, SSG·SFG/-40C/0.675V)일 때 | 위 KPI에 더해 **첫 MC 샘플로 Iread\_Fixed (Summary, purpose=iread\_summary\_nominal/center)** (v1.2.9) |
| 9 | iread\_summary\_sigma | Iread\_Sigma → 파생: Iread\_Minus3/6Sigma, CV\_I\_6Sigma, SSG에서 Iread\_Center/LocalSigma/Worst |
| 10, 11, 11a | bwrm dependency, margin\_temp\_low\_v, worst\_margin\_temp\_low\_v (SFG) | **BWRM Grand mean (grand job), BWRM Local sigma (local job)** |
| 11 | (파생) | TT/-40C/0.675V Grand BWRM → special bwrm\_low\_v, TT/125·150C Grand SNMR → special snmr\_low\_v |
| 12 | isb fixed\_dependency | Istby Fixed |
| 13 | isb\_summary | Isb (Summary), FFPG/125·150C/0.825V에서 Leakage\_Worst |
| 14 | retention\_special | Retention (Special) |
| CS | corner\_spec 전부 | Device DC/Variation/Leakage/Mismatch, Iread Fixed + G/L/G 1sigma, SNMR·BWRM Grand mean/1sigma, Iwrite, Istby 성분 7종, Iret 성분 6종. KPI 종류는 그대로이고, v1.2.9부터 Device DC·Leakage Fixed와 Iread Fixed는 grand 첫 샘플에서 계산 (source\_measure에 `@mc_first`) |

정리하면 dependency의 Iread는 Global/Local/Grand sigma가 모두 있고, SNMR과 BWRM은 Grand에서 mean, Local에서 sigma를 뽑습니다. v1.2.10부터 저전압(TT, worst FSG)의 SNMR도 Local sigma가 있습니다. v1.2.14부터 Iread의 모든 값(sigma, median, Fixed와 −3σ/−6σ 등 파생값)은 측정값 snmr\_iread로 계산합니다. 이전에는 snmr\_iread\_mot(snmr\_iread1과 snmr\_iread2 중 작은 값)을 썼습니다.

### 검토 사항 상태

1. **해결 (v1.2.5):** BWRM은 corner\_spec 밖에서 KPI가 없었습니다. 지금은 Grand mean과 Local sigma를 계산합니다.
2. **해결 (v1.2.5):** special\_report의 저전압 SNMR/BWRM 행이 비어 있었습니다. 지금은 Grand 값을 씁니다.
3. **해결 (v1.2.6):** SNMR/BWRM은 Grand에서 mean, Local에서 sigma를 뽑습니다.
4. **해결 (v1.2.6):** VOP 부동소수점 오차. job을 만들 때 온도와 VOP를 정리하므로 deck에 0.825가 그대로 들어갑니다. 0.825V job은 include 내용이 바뀌므로 한 번 다시 시뮬레이션됩니다.
5. **정정:** README에 "BWRM Global mean"이라는 설명이 있다고 적었던 것은 잘못이었습니다. 해당 문구는 없습니다.
6. **해결 (v1.2.8):** 리포트가 모드와 상관없이 쓰여서 device에서도 빈 special/summary 리포트가 생겼습니다. 지금은 job이 있는 리포트만 만듭니다.
7. **확인 필요 (v1.2.5):** grand 결과 파일의 첫 데이터 행이 variation 없는 nominal이라는 전제입니다. 실제 PrimeSim 출력으로 확인이 필요합니다.

## decks/includes 파일명 (v1.2.6 적용)

`runs/<profile>/_shared/` 아래 파일 이름에서 해시를 뺐습니다. 이름에는 파일 내용을 결정하는 값만 들어가고, variation은 global/local/grand 단어로 씁니다.

**이전 이름 (v1.2.5까지)**

- deck: `tr__model_A__HD__TT__3f9c1a2b7d4e.in`. 같은 코너의 fixed/global/local/grand deck이 해시로만 구분되었습니다.
- include: `include__model_A__HC__fixed__T125C__V0p825__nomc__noseed__0a1f….param`. 처음 만든 job의 variation이 이름에 붙어서 오해의 소지가 있었습니다.

**현재 규칙**

| 종류 | 형식 | 예 |
| --- | --- | --- |
| include | `inc__<model>__<cell>__T<온도>C__V<VOP>__seed<seed>.param` | `inc__model_A__HD__T125C__V0p825__seed12345.param` |
| deck (MC) | `<deck>__<model>__<cell>__<corner>__<global/local/grand>__mc<events>.in` | `tr__model_A__HD__TT__grand__mc10000.in` |
| deck (fixed) | `<deck>__<model>__<cell>__<corner>__fixed.in` | `isb__model_A__HD__TT__fixed.in` |

- include에는 MC나 variation 정보가 없으므로, 같은 조건이면 variation과 상관없이 include 하나를 같이 씁니다.
- 이름이 같은데 내용이 다르면(예: YAML의 W/L, ΔL, .lib를 바꾼 경우) 기존 파일을 덮어쓰지 않고 `__r2`, `__r3`을 붙입니다. 이름에 `__r2`가 보이면 같은 조건인데 입력이 달라졌다는 뜻입니다.
- reuse 판단은 지금처럼 파일 내용 기준입니다. 그래서 이름만 바뀐 기존 완료 run은 다시 돌리지 않습니다. 옛 해시 이름 파일은 지우지 않고 그대로 둡니다.
