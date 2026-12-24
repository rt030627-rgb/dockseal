# 타겟 팩 작성 체크리스트

이 문서는 새 DockSeal 타겟 팩을 준비하는 AI 보조 도구와 검토자를 위한 절차입니다. 팩은 입력과 출처를 묶는 형식일 뿐, 실행 승인을 부여하지 않습니다. 실행은 코어 `src/dockseal/allowlist.json` 또는 사용자가 명시한 `--allowlist` / `DOCKSEAL_ALLOWLIST`의 전체 핀 일치가 있어야 합니다.

## 팩 디렉터리

```text
packs/<target_id>/
  pack.yaml
  dataset_manifest.json
  README.md
```

리간드 JSONL, 수용체 PDB/PDBQT, 포즈, SQLite, 원본 데이터는 이 디렉터리에 넣거나 Git에 커밋하지 마세요. `pack.yaml`은 로컬 입력 파일 경로를 참조하고, 실행 시 각 파일의 SHA-256을 검증합니다.

## AI 작성 체크리스트

1. 사용자가 지정한 생물학적 표적과 공식 구조 자료를 확인합니다. PDB ID를 추측하거나 비슷한 구조로 대체하지 않습니다.
2. RCSB 원문과 실험 정보에서 공결정 리간드의 정체, 결합 포켓, chain ID(author/label 구분), 종, 변이, 리간드 residue 번호, 구조 해상도를 각각 확인하고 근거 URL을 기록합니다.
3. 구조 원본의 다운로드 URL과 SHA-256을 기록합니다. 대상 chain 추출, 결측 잔기 처리, 수소 추가, protonation, receptor PDBQT 생성 절차와 도구 버전을 재현 가능한 방식으로 남깁니다.
4. 공결정 리간드 좌표를 기준으로 `box_center`와 `box_size`를 산출하고, 실제 수용체 원자 및 결합 부위와 대조합니다. 임의 박스를 만들지 않습니다.
5. 데이터셋의 공식 출처, 이용 및 재배포 조건, 원본 archive 해시, 표적/라벨 정의, split 규칙, expected/observed 행 수, ligand JSONL 해시를 확인합니다. 샘플링이나 필터링은 출처 규칙과 다르면 하지 않습니다.
6. `dataset_manifest.json`은 실제 입력 해시와 카운트를 기록하고, `pack.yaml`의 모든 보안 핀은 그 manifest 및 준비된 수용체 파일의 실제 SHA-256과 일치하도록 작성합니다.
7. `pack_sha256`은 DockSeal의 canonical JSON 규칙으로 `target_id`, `pdb_id`, `chain`, `box_center`, `box_size`, 수용체 해시, 데이터셋 해시 및 허용된 manifest 해시 목록을 포함해 계산합니다. 숫자 정밀도나 대소문자를 임의로 바꾸지 않습니다.
8. 다음을 실행하고 출력을 기록합니다.

   ```bash
   dockseal pack validate packs/<target_id>
   dockseal run --pack packs/<target_id> --out /path/to/new-run
   ```

   첫 명령은 팩의 스키마와 내부 해시 정합성만 확인합니다. 둘째 명령만 실행 전에 코어 승인 핀과 전체 팩 digest를 비교하며, 원본 입력 파일 해시를 다시 검증합니다. 팩 내부 `approved`, `approval`, `trusted` 등의 필드는 권한으로 사용되지 않습니다.
9. 코어 allowlist 변경은 별도의 오너 승인과 검토가 필요합니다. 팩 작성자나 AI 보조 도구가 allowlist를 자동 수정하거나 승인 상태를 주장하지 않습니다.

## Hard Stop

아래 중 하나라도 해결되지 않으면 팩 생성 또는 실행을 중단하고 근거와 함께 오너 검토를 요청합니다.

- 공식 구조 출처와 PDB ID가 확인되지 않거나 PDB ID를 추측해야 하는 경우
- 공결정 리간드, 포켓, chain, 해상도, residue mapping 또는 구조 변이가 모호한 경우
- 좌표나 데이터의 이용 및 재배포 권리를 확인할 수 없는 경우
- 기대 행 수, 라벨 수, 원본 및 가공 파일 해시가 서로 맞지 않는 경우
- 준비된 수용체가 승인된 구조, chain, box 또는 수용체 해시 핀과 다를 경우
- Restricted-use 검토에서 차단되는 대상 또는 목적이 확인되는 경우
- 오너 승인 allowlist 항목이 없거나 어느 전체 팩 핀이라도 일치하지 않는 경우

## 선택 보조 도구: Antigravity Science 플러그인

Google Antigravity 앱에서 왼쪽 사이드바의 **Plugins**를 열고 **Marketplace** 탭으로 이동한 뒤 **Science** 선반에서 **Structural Biology**, **Chemistry**, **Scientific Literature** 플러그인을 각각 열어 **Add**를 선택합니다. 일부 2.x 앱에서는 Plugins가 **Customizations**로 표시될 수 있습니다. 공식 Marketplace 안내: [antigravity.google/docs/marketplace](https://antigravity.google/docs/marketplace/). Science 선반의 플러그인 목록: [antigravity.google/use-cases/science](https://antigravity.google/use-cases/science/).

플러그인 결과는 구조 및 문헌을 찾는 보조 근거로만 취급합니다. 공식 원자료, 이용권, 정확한 chain/리간드/해시 검증을 대신하지 않으며 allowlist 승인을 부여하지 않습니다.
