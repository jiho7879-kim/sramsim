# Reuse / 중복 시뮬레이션 추가 절감 검토 (v1.2.6 기준)

> 진행 상태 (2026-12-11): **1·2·3번 v1.2.9에 적용**, 5번 적용 안 함, 4·6번 보류. 적용 후 잡 수는 `docs/mode_outputs.md` 참고.

## 측정 방법

- 대상: `job_generator.generate_jobs` + `deck_builder.build_job` + `reuse.py` / `runner.run_all`
- 기본 YAML(`config/sram_compare.yaml` 구조, 모델 2개 × 셀 3개(HD/HC/ULL), 기본 Temp 4점/VOP 10점, MC 10000)로
  모든 모드의 잡을 실제로 빌드하고, 렌더링된 include/deck으로 fingerprint를 계산해 중복을 셌습니다.
- 숫자는 모두 **2모델 × 3셀 합계**입니다. 셀/모델 수에 비례합니다.

### 현재 모드별 잡 수

| 모드 | 전체 | MC | Fixed |
|---|---:|---:|---:|
| all | 1002 | 828 | 174 |
| device | 234 | 234 | 0 |
| margin | 690 | 594 | 96 |
| special | 318 | 222 | 96 |
| corner_spec | 792 | 462 | 330 |
| corner_spec_full_temp | 3168 | 1848 | 1320 |

비용은 사실상 MC 잡(10000 이벤트)이 좌우합니다. Fixed 잡은 LSF 슬롯/대기 오버헤드 절감 위주입니다.

### 현재 잘 되고 있는 것 (확인 완료)

fingerprint는 렌더링된 include+deck 내용과 simulator 버전만 보고, 모드/purpose/run_id는 무시합니다.
그래서 모드를 **순서대로** 돌리면 아래 겹침은 이미 재시뮬레이션 없이 재사용됩니다.

| 나중에 돌리는 모드 | 먼저 돌린 all에서 재사용되는 잡 (MC) |
|---|---:|
| corner_spec | 66 (42) |
| corner_spec_full_temp | 246 (168) |
| special | 318 (222) |

## 절감 후보

| # | 내용 | 절감 (잡 수) | 성격 | 확인 필요 |
|---|---|---|---|---|
| 1 | ✅ v1.2.9 적용 · Corner Spec TR/SNMR Fixed를 Grand 첫 샘플로 대체 | corner_spec −132 (−17%), full_temp −528 (−17%) | Fixed만 | 없음 (G 코너 확인됨) |
| 2 | ✅ v1.2.9 적용 · Special Iread Fixed(nominal/center)를 Grand 첫 샘플로 대체 | special/margin −12, all −18 | Fixed만 | 없음 (G 코너 확인됨) |
| 3 | ✅ v1.2.9 적용 · 한 배치 안의 동일 fingerprint 잡 중복 제출 방지 | all −18 | Fixed (설정에 따라 MC) | 없음 |
| 4 | 제출 중(SUBMITTED)인 동일 fingerprint 잡에 붙기 | 동시 실행 시 corner_spec −66(MC 42), full_temp −246(MC 168) | MC 포함 | 없음 |
| 5 | ~~프로파일 간 baseline 모델 재사용~~ | **적용 안 함** (사용자 결정 2026-12-11) | - | - |
| 6 | (reuse 외) Global MC 축소/유도 | all MC −156, corner_spec MC −132 | MC | 도메인 판단 |

### 1. Corner Spec: TR/SNMR Fixed → Grand 첫 샘플 (v1.2.5 규칙 확장)

- 현재 `_generate_corner_spec_jobs`는 코너×온도마다 `tr fixed`, `snmr_iread fixed`를 **같은 조건의 Grand MC와 함께** 따로 만듭니다.
  v1.2.5의 "Grand 첫 샘플 = 무변동 = Fixed" 규칙이 dependency에만 적용되고 Corner Spec에는 빠져 있습니다.
- 절감: corner_spec 792 → 660 (−132), corner_spec_full_temp 3168 → 2640 (−528). 모두 Fixed 잡입니다.
- **확인됨 (2026-12-11, 사용자)**: G 코너(FFG/SSG/FSG/SFG)도 Grand 첫 샘플이 Fixed와 같습니다. 따라서 11개 코너 전부 적용 가능합니다 (−132 / −528).

### 2. Special Iread Fixed → Grand 첫 샘플

- `iread_summary_center` (SSG/SFG, −40°C, VOP×0.9, Fixed)는 `worst_margin_temp_low_v`의 SSG/SFG Grand(같은 −40°C, VOP×0.9)와 조건이 같습니다.
  special/margin/all 모두 그 Grand 잡이 함께 생성되므로 Fixed 12개를 제거할 수 있습니다. (G 코너도 첫 샘플 = Fixed 확인됨)
- `iread_summary_nominal` (TT/25°C/VOP, Fixed)은 dependency SNMR Grand TT/25/VOP 첫 샘플로 대체 가능합니다.
  이 Grand 잡은 all/margin에만 있으므로 all에서만 −6입니다. (special 단독 실행에서는 Fixed 유지)

### 3. 한 배치 안의 중복 제출 방지 (코드 결함 성격)

- `run_all`은 제출 전에 **이미 COMPLETED인** 런만 인덱싱합니다. 같은 배치 안에서 run_id는 다르지만 fingerprint가 같은 잡 2개는 둘 다 제출됩니다.
- 기본 설정에서 실측: all 모드에서 `isb fixed_dependency`와 `isb_summary`의 TT/25·125·150°C/VOP가 동일 덱 → 18개 중복 제출.
- 설정에 따라 MC 중복도 생깁니다. 예: `vop.points`에 0.675(=0.75×0.9)를 넣으면 dependency Grand와 margin_temp_low_v Grand가 25°C에서 겹치고,
  `dependency_corners`에 SSG/SFG를 넣으면 worst_margin/iread_summary_sigma와 겹칩니다.
- 제안: 제출 직전 fingerprint로 그룹핑해 대표 1개만 제출하고, 나머지는 LSF 대기 후 `record_reuse`로 연결. 결과 해석은 바뀌지 않습니다.

### 4. 제출 중인(SUBMITTED) 동일 fingerprint 잡에 붙기

- 현재 cross-run 재사용은 COMPLETED만 대상입니다. all이 아직 돌고 있는 동안 CLI로 corner_spec을 따로 돌리면 겹치는 잡을 다시 제출합니다.
- GUI는 한 번에 하나의 프로세스만 돌리므로 GUI 사용자에게는 영향이 작습니다. CLI 병렬 실행을 쓰신다면 의미가 있습니다.
- 제안: ReuseIndex가 SUBMITTED(+job_ids, fingerprint 일치) 런도 후보로 보고, 그 LSF job id를 추적한 뒤 완료 시 reuse로 연결.

### 5. 프로파일 간 baseline 모델 재사용

> **적용 안 함** (2026-12-11 사용자 결정). 아래는 기록용입니다.

- 쉽게 말해: 재사용은 같은 YAML(profile.id) 안에서만 찾습니다. 예를 들어 `nodeX_AvsB.yaml`로 A vs B를 돌린 뒤 `nodeX_AvsC.yaml`(profile.id 다름)로 A vs C를 돌리면, A 모델 결과는 이미 있는데도 A 쪽을 전부 다시 돌립니다. 같은 YAML에서 target만 B→C로 바꾸면 A는 재사용됩니다.
- 재사용 인덱스는 `runs/<profile_id>/`만 스캔합니다. fingerprint는 내용 기반이라 다른 프로파일에 같은 baseline 런이 있어도 못 찾습니다.
- A vs B 다음에 A vs C를 **다른 YAML / 다른 profile.id**로 돌리면 A(baseline) 쪽 절반을 전부 다시 돌립니다. 같은 profile.id에서 target만 바꾸면 이미 재사용됩니다.
- 절감: 해당 시나리오에서 모드별 잡의 약 50% (all 기준 −501, 그중 MC 414).
- 제안(opt-in): `reuse.extra_roots: [runs/<다른 profile>]`. 재사용 소스 경로를 현재 `run_dir.parent / source_dir`(같은 루트 가정)에서 절대 경로로 바꿔야 합니다.
- **질문**: 실제로 비교마다 YAML/profile.id를 새로 만드시나요? 그렇다면 가장 큰 절감 항목입니다.

### 6. (reuse 외 비용 레버) Global MC

- reuse로는 줄일 수 없지만 MC 비용에서 큰 덩어리라 참고로 적습니다. 결과 정의가 바뀌므로 도메인 판단이 필요합니다.
- Global MC 잡: all 156개(MC의 19%: TR 78 + SNMR/Iread 78), corner_spec 132개(29%), full_temp 528개.
- 선택지 A: Global은 1σ만 쓰므로 `mc_events`를 변동별로 설정(예: Global 2000). σ 추정 상대오차 ≈ 1/√(2N): 10000→0.7%, 2000→1.6%. Global 잡 이벤트 −80%.
- 선택지 B: σ_global ≈ √(σ_grand² − σ_local²)로 유도해 Global 잡 제거. 독립·선형 근사라 Iread처럼 비선형인 항목은 오차가 생길 수 있어 권하지 않습니다.

## False miss(재사용돼야 하는데 놓치는 경우) 점검

| 항목 | 영향 | 판단 |
|---|---|---|
| deck 첫 줄 `* PDK Version:` 주석은 빌드 시점에 .lib 헤더를 읽을 수 있을 때만 들어감 | .lib을 못 읽는 호스트에서 빌드하면 모든 덱 해시가 달라져 **전 모드 전체 miss** (반대도 동일) | 위험 중. 빌드/제출 호스트가 같으면 문제 없음. 개선안: 읽기 실패 시 빌드 경고 또는 중단 |
| `profile.id` 변경 | runs 루트가 바뀌어 전체 miss | 5번과 동일 |
| 옛 `_shared/` 파일 삭제 | 기존 런 검증 시 metadata에 적힌 옛 shared 경로(v1.2.6 이전 hash 이름)를 다시 읽으므로, 지우면 그 런은 검증 실패 → 재시뮬레이션 | 운영 주의: `_shared/`의 옛 파일은 지우지 말 것 |
| include의 seed가 Fixed 잡에도 들어감 | seed를 바꾸면 결과가 같은 Fixed 잡도 miss | 영향 작음(seed는 거의 안 바꿈). 수정 불필요 |
| `runs/<profile>/` 공유 구조 | 지금은 모든 모드가 한 runs 루트를 써서 cross-mode 재사용이 됨 | **다른 스레드의 출력 경로 변경(results/&lt;profile&gt;/&lt;mode&gt;/) 시 runs는 모드별로 나누면 안 됨.** 나누면 위 "잘 되고 있는 것" 표의 재사용이 모두 사라짐 |

검토했지만 문제없던 것: 숫자 포맷(`_clean_number` + `.12g`)은 모드 간 일관, `mc_events`는 Fixed 덱에 영향 없음(항상 1),
덱/인클루드 파일 이름·`run.in` 제목·purpose는 fingerprint에 들어가지 않음, 재사용된 런을 다시 소스로 쓰는 체인도 검증됨.
W 파라미터는 TR 덱 Vt 측정식에서 실제로 쓰이므로 fingerprint에 포함되는 것이 맞습니다.

## 추천 순서

1. **3번(배치 내 중복 제출 방지)**: 결과 정의 변화 없음, 위험 낮음, 설정 확장 시 MC 중복까지 막아줌.
2. **1·2번(Grand 첫 샘플 확장)**: G 코너 확인 완료, 바로 적용 가능. Corner Spec 잡 수 17% 감소.
3. ~~5번~~: 적용 안 함 (사용자 결정).
4. 4번은 CLI 병렬 실행을 쓰실 때만, 6번은 도메인 판단 후.
