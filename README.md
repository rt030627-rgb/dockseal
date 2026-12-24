# DockSeal

> 본 프로젝트는 신약 발명이나 의학적 효능을 주장하지 않습니다. 재현 가능한 계산 파이프라인의 엔지니어링, 버그, 벤치마크 한계를 공개하는 실험입니다.

DockSeal은 공개된 구조생물학 자료와 물리 기반 도킹 도구를 재현 가능한 CLI 파이프라인으로 연결하는 오픈소스 가상 스크리닝 벤치마크 프로젝트입니다. 결과는 후보 우선순위화와 공개 벤치마크 검증에만 사용합니다.

## 현재 범위

저장소는 단계별 체크포인트로 개발합니다. 구현되지 않은 단계는 계획으로 구분하며, 검증하지 않은 벤치마크 수치나 성능 주장을 기록하지 않습니다. 허용 목록은 기본 거부 방식이며 공식 구조 근거를 확인한 표적만 실행 대상으로 추가합니다.

## H0 코어 계약

- 실행 매니페스트는 정규 바이트 규칙과 SHA-256 sidecar를 산출물 해시보다 먼저 검증합니다. 사전 H0 실행은 경고를 내는 읽기 전용 호환 경로로 확인합니다.
- 재개 결과는 불변 세대 디렉터리에 기록한 뒤 단일 활성 포인터로 게시합니다. 분자량 Null-1은 내림차순이며, ROC-AUC도 점수를 소수 둘째 자리로 반올림한 뒤 동점을 비교합니다.
- 허용 목록은 패키지 리소스에서 읽고, 타겟, 구조, chain, 박스, 수용체 및 데이터셋 digest를 함께 고정합니다.

세부 계약, 측정된 한계, Stage 5 재계산 값은 [Stage H0 문서](docs/stage-h0.md)와 [비원본 Stage 5 영수증](docs/stage5-human-pack-receipt.json)을 참고하세요. H1의 인간용 export와 H2의 교체형 팩에 이어 H3 Colab 노트북([notebooks/dockseal_colab_pack_runner.ipynb](notebooks/dockseal_colab_pack_runner.ipynb))과 캐시 스냅샷 복구 지원도 구현했습니다. 실제 Colab/GPU 런타임 실행 검증은 아직 하지 않았습니다. ARM64 교차 아키텍처 테스트와 Docker 빌드도 미실행이며, CI에는 `ruff format --check` 게이트가 포함되지 않습니다. 자세한 내용은 [STATUS.md](STATUS.md)를 참고하세요.

## 설계 원칙

- 동일 입력, 시드, 환경, 스레드 설정을 기록해 재현성을 검증합니다.
- 리간드별 실패를 구조화된 레코드로 남기며 조용한 실패를 허용하지 않습니다.
- 공개 학술 벤치마크 표적만 명시적 허용 목록으로 실행합니다.
- 코어는 Apache License 2.0을 유지합니다. GPL 계열 도구를 코어 의존성에 포함하지 않습니다.
- 대용량 데이터 원본, 실행 산출물, 비밀값은 Git에 커밋하지 않습니다.

## 아키텍처 개요

1. 허용 목록과 실행 설정을 확인하는 보안 게이트
2. 고정 환경에서의 리간드 전처리와 Vina 도킹 작업자 풀
3. 포즈 검증, 결과 및 실패 로그 기록
4. 실행 매니페스트와 벤치마크 지표 생성
5. 재현성 비교, 아키텍처 범위 캐시, 재개, 표적 분리 재랭킹

같은 아키텍처에서 동일 환경과 설정을 이용한 결과와 다른 아키텍처의 결과는 구분해 보고합니다. 아키텍처가 다르면 캐시를 공유하지 않습니다. 다른 기계에서 첫 실행의 캐시 적중률 0은 설계에 따른 결과입니다. 캐시 키에는 receptor PDBQT, ligand PDBQT, 포켓 박스, Vina 버전, seed, Vina CPU 스레드 수, 플랫폼/아키텍처를 포함합니다. 캐시 엔트리의 손상이나 SHA-256 불일치는 종료 코드 50 `CACHE_CORRUPT`로 처리합니다.

## 사용

`--cpu`는 Vina 작업자 하나의 스레드 수이고 `--workers`는 병렬 프로세스 수입니다. 작업 재개는 같은 출력 디렉터리와 동일 입력 서명을 사용합니다. 워커는 결과만 반환하고 포즈 파일과 SQLite WAL 데이터베이스는 부모 프로세스가 기록합니다.

```bash
dockseal run --config configs/tiny.yaml --cpu 1 --workers 2 --out /tmp/dockseal-tiny
dockseal run --config configs/tiny.yaml --cpu 1 --workers 2 --resume --out /tmp/dockseal-tiny
dockseal verify --run-dir /tmp/dockseal-tiny
dockseal pack validate packs/TP53
dockseal run --pack packs/TP53 --cpu 1 --workers 2 --out /tmp/dockseal-tp53
```

## 교체형 타겟 팩

`packs/<target_id>/`에는 `pack.yaml`, `dataset_manifest.json`, `README.md`를 둡니다. 원본 ligand JSONL, PDB/PDBQT, 포즈, SQLite와 실행 데이터는 팩이나 Git에 넣지 않습니다. `dockseal pack validate <pack_dir>`는 팩 스키마와 내부 해시만 검사하며 실행 승인으로 볼 수 없습니다. `dockseal run --pack <pack_dir>`는 패키지에 번들된 코어 allowlist 또는 명시적 `--allowlist` / `DOCKSEAL_ALLOWLIST`와 타겟, 구조, chain, box, 수용체 및 데이터셋의 전체 핀이 모두 일치하는지 확인한 뒤 실제 입력 파일 해시를 검증하고 기존 pipeline을 실행합니다. allowlist의 current-working-directory fallback은 없습니다. 팩 내부의 `approved` 같은 자기신고 값은 무시됩니다. 새 팩 작성 기준은 [PACK_TEMPLATE.md](PACK_TEMPLATE.md)입니다.

`scripts/stage6_evaluation.py`는 TP53 학습 후 ESR_antago 평가와 ESR_antago 학습 후 TP53 평가만 허용합니다. 표적 평가 데이터는 피처 표준화나 모델 적합에 사용하지 않습니다. 물리화학 ablation은 출판된 Rule of Five의 0-위반 기준(MW <= 500 Da, HBD <= 5, HBA <= 10, LogP <= 5)을 사용하며, 도킹 효능의 주장으로 해석하지 않습니다. CLI 계약은 `dockseal run`, `dockseal pack validate`, `dockseal verify`, `dockseal verify-repro`, `dockseal export-csv`입니다.

## 책임 있는 사용

허용 목록은 기본 거부로 동작하며 현재는 핀 검증된 TP53와 ESR_antago 항목만 포함합니다. 임의의 PDB 파일을 받아 실행하는 기능을 제공하지 않습니다. 병원체, 독소, 통제약물 관련 표적 또는 목적에는 사용하지 않습니다. 세부 원칙은 [RESPONSIBLE_USE.md](RESPONSIBLE_USE.md)를 확인하세요.

## 라이선스

DockSeal 코어는 Apache License 2.0으로 배포됩니다. 외부 도구와 데이터의 각 라이선스 및 이용 조건은 별도로 확인해야 합니다.

<details>
<summary>개발 단계와 검증</summary>

체크포인트와 실행 게이트는 [STATUS.md](STATUS.md)에 기록합니다. 문서와 코드의 정적 검사는 `Makefile`의 `lint`, `test`, `audit` 타깃으로 실행합니다.

</details>
