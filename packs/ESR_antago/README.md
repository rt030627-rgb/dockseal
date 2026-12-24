# ESR_antago human pack

이 디렉터리는 ESR_antago 타겟 팩의 보안 메타데이터와 데이터 출처 manifest만 포함합니다. 원본 ligand JSONL 및 준비된 수용체 PDB/PDBQT 파일은 팩이나 Git에 포함하지 않습니다.

`pack.yaml`의 입력 경로는 저장소 루트 아래 `data/stage5/ESR_antago/ligands.jsonl`, `data/stage5_targets/ESR_antago/receptor_chainA.pdb`, `data/stage5_targets/ESR_antago/receptor.pdbqt`를 가리킵니다. 이 로컬 파일이 없으면 해당 입력을 공식 출처와 기록된 SHA-256으로 별도 준비해야 합니다. 실행은 ligand, receptor PDB, receptor PDBQT, dataset manifest 및 전체 팩 핀을 각각 검증합니다.

`dockseal pack validate packs/ESR_antago`은 스키마와 팩 내부 해시 정합성만 검사합니다. 실행 허가는 패키지 내장 코어 allowlist 또는 명시적 allowlist에 있는 오너 승인 항목과 모든 보안 핀이 일치할 때만 성립합니다. 팩의 자체 승인 주장은 권한이 아닙니다.
