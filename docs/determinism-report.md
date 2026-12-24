# Stage 4: 결정론 및 스레드 수 실험

## 결론

Stage 4 게이트를 통과했다. CPU1_A와 CPU1_B는 실행 시각, run ID, 리간드 결과의 runtime_sec를 제외한 뒤 manifest와 JSONL이 일치했다. CPU1_A와 CPU4는 50개 점수 모두 같았고, PDBQT 및 SDF 포즈 파일도 각각 50개 전부 바이트 단위로 같았다. CPU1과 CPU4의 채점 대상 top 1% 리간드도 같았다.

## 실행 조건

- 입력: `configs/tiny.yaml`, 50개 리간드, `global_seed=42`
- CPU1_A: Stage 3에서 실제 실행한 `/tmp/dockseal_tiny` 결과를 재사용해 `/tmp/repro_cpu1_a`에 복사했다. CPU1_A를 위해 도킹을 다시 실행하지 않았다.
- CPU1_B: 동일 입력과 시드로 새 `--cpu 1` 실행, `/tmp/repro_cpu1_b`
- CPU4: 동일 입력과 시드로 새 `--cpu 4` 실행, `/tmp/repro_cpu4`
- 환경: Linux x86_64, Python 3.11.16, Vina 1.2.7, exhaustiveness 8, 9 poses, score rounding 2 decimals
- 전처리 성공 50/50, 도킹 성공 50/50, 실패 0건, PoseBusters 제외 1건, 채점 가능 49건
- 세 실행 모두 `dockseal verify`를 통과했다.

Vina `REMARK VINA RESULT` 값은 Stage 3에서 실제 출력 50건 모두 소수점 셋째 자리까지 표시됨을 확인했다. 따라서 점수 원시값은 보존하고 랭킹은 `round(score, 2)` 후 `ligand_id`로 타이브레이크하는 기존 설정을 사용했다.

## CPU1_A와 CPU1_B

JSONL의 각 docking 결과에서 `runtime_sec`를 제거한 뒤 저장 형식으로 직렬화해 비교했다. 정규화한 `ligand_result.jsonl`은 바이트 단위로 일치했고 SHA-256은 다음과 같다.

`3748e5c5c0ca24e9b5571142e33a3a9322a4a54190e26200007e5f2c7cc3b381`

Manifest 비교에서는 `created_at_utc`와 `run_id`를 제외하고, manifest 안의 `ligand_result.jsonl` 해시를 정규화한 JSONL의 해시로 교체했다. 이 조건에서 두 manifest도 일치했다. 따라서 동일 기계, 동일 입력, 동일 시드의 CPU1 재현성 게이트를 통과했다.

## CPU1_A와 CPU4

| 비교 항목 | 실측 결과 |
|---|---:|
| 점수 비교 | 50/50 리간드 |
| 절대 점수 차이 0.01 kcal/mol 이하 | 50/50, 100% |
| 최대 절대 점수 차이 | 0 kcal/mol |
| 서로 다른 원시 점수 | 0/50 |
| PDBQT 파일 바이트 일치 | 50/50 |
| SDF 파일 바이트 일치 | 50/50 |
| PDBQT 원자 좌표 직접 비교 최대 RMSD | 0 Å |
| 채점 대상 top 1% | CPU1_A와 CPU4 모두 `active_017_144205296` |
| top 1% 집합 변동 | 0개 |

Top 1%는 `record_status == "OK"`인 49건에 Stage 3 랭킹 규칙을 적용했다. `max(1, floor(0.01 * 49))`에 따라 상위 1건을 비교했다. PoseBusters에 걸린 1건은 채점 대상에서 제외됐다.

## 판정

이번 동일 호스트 실험에서는 CPU1과 CPU4 사이에 점수, 포즈 파일, 포즈 좌표, top 1% 집합 차이가 없었다. 기본 실행 설정은 Runbook에 따라 CPU1로 유지한다. 이번 실험은 Linux x86_64 한 환경의 결과이며, 다른 CPU 아키텍처 간 재현성 검증을 의미하지 않는다.

원시 산출물은 `/tmp/repro_cpu1_a`, `/tmp/repro_cpu1_b`, `/tmp/repro_cpu4`에 두었으며 대용량 산출물을 Git에 추가하지 않았다.
