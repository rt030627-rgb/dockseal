# 1편 근거 패키지

확인 기준일: 2026-12-24. 아래의 `[확정]`은 연결한 1차 출처가 해당 범위의 문구를 직접 뒷받침한다는 뜻이다. `[미검증]`은 원래 주장이 넓거나 수치·재배포 조건을 끝까지 확인하지 못했다는 뜻이며, 일부 사실이 확인됐더라도 이를 확정으로 확대하지 않았다.

## 공개 전에 확인할 12개 주장

### 1. GNINA 최신 릴리스

**[확정]** 확인 시점에 GNINA 공식 GitHub Releases는 v1.3.3을 `Latest`로 표시하고 태그 목록에서도 가장 최근 태그로 둔다. 이 판단은 공개 Releases와 태그에 한정된다.

출처: [공식 Releases](https://github.com/gnina/gnina/releases), [v1.3.3](https://github.com/gnina/gnina/releases/tag/v1.3.3), [태그](https://github.com/gnina/gnina/tags)

### 2. “AI 설계 약 FDA 승인 0개”

**[미검증]** FDA의 공개 목록과 AI 관련 발표는 “AI가 설계한 약은 승인 0개”라는 전칭 결론을 뒷받침하지 않는다. Drugs@FDA는 CBER 제품을 포함하지 않고, FDA 자료도 승인된 제품을 AI 설계 여부로 분류하지 않는다. 따라서 검색 결과에 반례가 없다는 이유로 0개라고 쓰지 않는다.

출처: [Drugs@FDA](https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm), [Drugs@FDA FAQ](https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=faq.page), [FDA AI for Drug Development](https://www.fda.gov/about-fda/center-drug-evaluation-and-research-cder/artificial-intelligence-drug-development), [AIM-NASH 발표](https://www.fda.gov/drugs/drug-safety-and-availability/fda-qualifies-first-ai-drug-development-tool-will-be-used-mash-clinical-trials)

### 3. 임상 성공률 수치

**[미검증]** Jayatunga 등은 2023년 12월 기준으로 분석한 AI 발굴 분자에서 1상 24개 중 21개 성공(논문이 보고한 범위 80~90%), 2상 10개 중 4개 성공(40%)을 서술한다. 9~18%는 관찰된 승인율이 아니라, 일부 단계별 성공률을 연결한 전임상부터 전체 임상까지의 가정적 성공확률이다. 원래 주장에는 역사적 비교 기준도 포함되지만, 보충자료 표의 행별 데이터는 직접 확인하지 못했다. 따라서 전체 수치 묶음은 미검증으로 둔다.

출처: [Drug Discovery Today 논문](https://doi.org/10.1016/j.drudis.2024.104009), [PubMed](https://pubmed.ncbi.nlm.nih.gov/38692505/)

### 4. RCSB PDB 데이터 라이선스

**[확정]** RCSB PDB Usage Policy는 PDB archive 데이터 파일과 RCSB PDB programmatic API의 데이터가 CC0 1.0 Universal로 제공된다고 명시한다. 이는 사이트의 모든 콘텐츠에 대한 포괄적 라이선스가 아니다.

출처: [RCSB PDB Usage Policy](https://www.rcsb.org/pages/usage-policy), [wwPDB Usage Policy](https://www.wwpdb.org/about/usage-policies)

### 5. AlphaFold DB 라이선스

**[미검증]** 일반 AlphaFold 예측 데이터는 CC BY 4.0으로 표시되지만, AlphaFold Kinome 데이터는 CC BY-NC 4.0 예외다. 따라서 모든 AlphaFold 데이터가 예외 없이 CC BY 4.0이라는 넓은 문구는 쓰지 않는다.

출처: [AlphaFold FAQ](https://alphafold.ebi.ac.uk/faq), [License and Disclaimer](https://alphafold.ebi.ac.uk/assets/License-Disclaimer.pdf), [EMBL-EBI Terms](https://www.ebi.ac.uk/about/terms-of-use)

### 6. LIT-PCBA 배포 조건

**[미검증]** 공식 페이지에서 공개 다운로드와 벤치마킹용 자료 제공은 확인된다. 그러나 LIT-PCBA 전용 라이선스, 재배포 허용 범위, 상업적 이용 조건은 확인되지 않았다. 다운로드 가능하다는 사실을 재배포 허가로 해석하지 않는다.

출처: [LIT-PCBA 배포 페이지](https://drugdesign.unistra.fr/LIT-PCBA/), [데이터 구성](https://drugdesign.unistra.fr/LIT-PCBA/page2.htm), [원 논문](https://doi.org/10.1021/acs.jcim.0c00155)

### 7. ZINC22와 Enamine REAL 약관

**[미검증]** ZINC22는 무료 사용과 다운로드를 허용하지만, 주요 부분을 재배포하려면 John Irwin의 명시적 서면 허가가 필요하다고 안내한다. Enamine 약관은 일부 데이터 이용과 내부 연구를 허용하면서 대량 재공개·상업적 배포·경쟁 DB 구축을 제한한다. 다만 특정 REAL 파일이 어느 Enamine 데이터 범주에 속하는지 확인하지 못해 해당 파일의 재배포 조건은 확정할 수 없다.

출처: [ZINC CartBlanche](https://cartblanche.docking.org/), [ZINC 이용 약관](https://wiki.docking.org/index.php/Terms_And_Conditions), [Enamine 이용 약관](https://enamine.net/terms-of-use), [REAL Database](https://enamine.net/compound-collections/real-compounds/real-database)

### 8. OpenFold3와 RosettaFold3 라이선스

**[확정]** OpenFold3 공식 README는 코드와 모델 파라미터를 Apache License 2.0으로 표시한다. RosettaCommons Foundry의 RF3 공식 저장소 LICENSE는 코드와 README가 가리키는 모델 가중치에 BSD 3-Clause를 적용한다고 명시한다. 저장소 범위 확인이며 모든 의존성의 라이선스를 뜻하지 않는다.

출처: [OpenFold3 README](https://github.com/aqlaboratory/openfold-3), [OpenFold3 LICENSE](https://github.com/aqlaboratory/openfold-3/blob/main/LICENSE), [Foundry README](https://github.com/RosettaCommons/foundry), [Foundry LICENSE](https://github.com/RosettaCommons/foundry/blob/production/LICENSE.md)

### 9. Boltz-2 가중치

**[확정]** 공식 Boltz 저장소는 코드와 가중치 모두 MIT라고 명시하며, 공식 Hugging Face `boltz-community/boltz-2` 모델 카드도 MIT를 표시한다. 이 결론은 공식 upstream 배포물에 한정되고 제3자 미러나 파생 모델에 자동 적용되지 않는다.

출처: [Boltz README](https://github.com/jwohlwend/boltz), [Boltz LICENSE](https://raw.githubusercontent.com/jwohlwend/boltz/main/LICENSE), [공식 Hugging Face 모델 카드](https://huggingface.co/boltz-community/boltz-2), [모델 카드 README](https://huggingface.co/boltz-community/boltz-2/raw/main/README.md)

### 10. TxGemma VRAM 수치

**[미검증]** TxGemma 2B의 VRAM 5.2GB 수치는 직접 확인되지 않았다. 공식 자료의 T4 실행 안내나 4-bit 양자화 예시는 특정 조건에서의 피크 VRAM 측정값이 아니다. 이 수치를 실측값처럼 인용하지 않는다.

출처: [TxGemma 2B 모델 카드](https://huggingface.co/google/txgemma-2b-predict), [Gemma Cookbook 예제](https://github.com/google-gemini/gemma-cookbook/blob/main/TxGemma/%5BTxGemma%5DAgentic_Demo_with_Hugging_Face.ipynb), [Gemma 저장소](https://github.com/google-deepmind/gemma)

### 11. HAI-DEF 이용 약관

**[확정]** Google 공식 HAI-DEF Terms의 2024-11-15 표기본 Section 3.2는 Prohibited Use Policy의 제한 용도, 의료기기 제조자로 간주될 수 있는 용도, 법률 위반 용도를 금지하며 배포자에게 후속 이용자 계약으로 제한을 집행하고 약관 사본을 제공하도록 요구한다. 금지 조항이 있다는 확인이지 모든 임상·연구 사용이 일률적으로 금지된다는 뜻은 아니다.

출처: [HAI-DEF Terms](https://developers.google.com/health-ai-developer-foundations/terms), [Prohibited Use Policy](https://developers.google.com/health-ai-developer-foundations/prohibited-use-policy)

### 12. AAPS Journal 게재일

**[확정]** Springer 공식 페이지는 Published와 Version of record 날짜를 2026-12-10으로 표시한다. 같은 페이지의 권·호 표기는 Volume 29, article 14 (2027)이므로 온라인 Version of record 날짜와 권·호 연도를 구분한다. arXiv의 2026-05-03 날짜는 별도 기록이다.

출처: [Springer 논문 페이지](https://link.springer.com/article/10.1208/s12248-026-01328-6), [arXiv 기록](https://export.arxiv.org/api/query?id_list=2605.01681)

## Stage 2, 4, 5 실행 로그와 산출물

아래의 `/tmp` 경로는 이 실행 환경에 보관된 산출물 위치다. 원본 데이터와 실행 결과는 저장소에 추가하지 않았다.

- **Stage 2 보안 게이트:** [GitHub Actions run 51373157934](https://github.com/rt030627-rgb/dockseal/actions/runs/51373157934)은 저장된 전체 CI 로그다. 관련 테스트는 `tests/test_security_gate.py`; 요약은 [`STATUS.md`](../STATUS.md)의 Stage 2 항목이다. 별도 로컬 stdout 파일은 보관하지 않았다.
- **Stage 4 재현성 및 스레드 실험:** 요약은 [`docs/determinism-report.md`](determinism-report.md). 원시 실행 디렉터리는 `/tmp/repro_cpu1_a`, `/tmp/repro_cpu1_b`, `/tmp/repro_cpu4`이며 각 디렉터리에 `run_manifest.json`, `ligand_result.jsonl`, `errors.jsonl`, `benchmark_report.json`, `results.sqlite`, 포즈 파일이 있다.
- **Stage 5 TP53:** 전체 실행 결과 디렉터리 `/tmp/dockseal_stage5_runs/tp53_full`; 주요 파일은 `run_manifest.json`, `ligand_result.jsonl`, `errors.jsonl`, `benchmark_report.json`, `results.sqlite`다.
- **Stage 5 ESR_antago:** 전체 실행 결과 디렉터리 `/tmp/dockseal_stage5_runs/esr_antago_full`; 주요 파일은 `run_manifest.json`, `ligand_result.jsonl`, `errors.jsonl`, `benchmark_report.json`, `results.sqlite`다. Stage 5의 수치와 검증 요약은 [`STATUS.md`](../STATUS.md)에 기록되어 있다.
