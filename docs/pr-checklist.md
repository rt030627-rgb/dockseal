# PR 체크리스트

## 변경 전 제출

- [ ] 현재 브랜치가 `feat/phase2-parallel-rerank`인지 확인한다.
- [ ] `make lint`가 Exit 0으로 끝난다.
- [ ] `make test`가 Exit 0으로 끝난다.
- [ ] `make audit`가 Exit 0으로 끝난다.
- [ ] `python3 scripts/check_no_emdash.py`가 0건을 보고한다.
- [ ] `make demo-tiny`가 Exit 0으로 끝나고 마지막 `dockseal verify`가 통과한다. 실행 시간은 600초 이내이며, 출력 디렉터리 경로와 시간을 PR 설명에 남긴다.
- [ ] GitHub Actions가 제출 커밋에서 Green이다.

## 근거와 공개 문구

- [ ] `docs/post1-evidence.md`의 출처를 확인하고 `[확정]`과 `[미검증]` 표시를 유지한다.
- [ ] “AI 설계 약 FDA 승인 0개”처럼 전칭으로 확인되지 않은 문구를 확정 사실처럼 쓰지 않는다.
- [ ] LIT-PCBA 재배포 권리, AlphaFold Kinome 예외, 특정 Enamine REAL 파일 약관, TxGemma VRAM 수치를 확인된 것처럼 쓰지 않는다.
- [ ] 임상 성공률과 9~18% 수치를 관찰된 승인율처럼 표현하지 않는다.
- [ ] Stage 2, 4, 5의 보존된 로그와 산출물 경로를 `docs/post1-evidence.md`에 연결한다.

## 저장소 위생

- [ ] 대용량 원본 데이터, 실행 산출물, 비밀값이 변경 목록에 없다.
- [ ] 신규 공개 성능 주장은 실행 근거와 함께 제한을 명시한다. Stage 6 재랭커의 일반 성능 향상을 주장하지 않는다.
- [ ] `git diff --check`가 통과한다.
