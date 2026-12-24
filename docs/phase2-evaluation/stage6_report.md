# Stage 6 표적 분리 평가

표적 분할: `TP53->ESR_antago` 및 `ESR_antago->TP53`

모집단은 7개 피처가 모두 유효한 완료 도킹 레코드로 구성합니다. 전처리 또는 도킹 실패는 완료 도킹 기준 활성물질 수의 분모에서 제외합니다.
피처 표준화와 모델 적합은 학습 표적에서만 수행하며, 평가 표적 라벨은 지표 계산에만 사용합니다.

## 표적 분할: `TP53->ESR_antago`

| 조합 | PoseBusters | Rule of Five | 재랭커 | EF1 | 활성 회수율 | 활성 회수율 손실 | 유지 레코드 수 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| baseline | off | off | off | 2.276807 | 1.000000 | 0.000000 | 3907 |
| posebusters_only | on | off | off | 2.419974 | 0.954545 | 0.045455 | 3659 |
| rule_of_five_only | off | on | off | 2.522297 | 0.909091 | 0.090909 | 3733 |
| reranker_only | off | off | on | 1.138403 | 1.000000 | 0.000000 | 3907 |
| posebusters_and_rule_of_five | on | on | off | 2.607792 | 0.875000 | 0.125000 | 3514 |
| posebusters_and_reranker | on | off | on | 1.209987 | 0.954545 | 0.045455 | 3659 |
| rule_of_five_and_reranker | off | on | on | 2.522297 | 0.909091 | 0.090909 | 3733 |
| all_three_enabled | on | on | on | 2.607792 | 0.875000 | 0.125000 | 3514 |

## 표적 분할: `ESR_antago->TP53`

| 조합 | PoseBusters | Rule of Five | 재랭커 | EF1 | 활성 회수율 | 활성 회수율 손실 | 유지 레코드 수 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| baseline | off | off | off | 4.699908 | 1.000000 | 0.000000 | 3409 |
| posebusters_only | on | off | off | 4.761905 | 0.984375 | 0.015625 | 3300 |
| rule_of_five_only | off | on | off | 1.684426 | 0.953125 | 0.046875 | 3288 |
| reranker_only | off | off | on | 4.699908 | 1.000000 | 0.000000 | 3409 |
| posebusters_and_rule_of_five | on | on | off | 1.712366 | 0.937500 | 0.062500 | 3185 |
| posebusters_and_reranker | on | off | on | 4.761905 | 0.984375 | 0.015625 | 3300 |
| rule_of_five_and_reranker | off | on | on | 1.684426 | 0.953125 | 0.046875 | 3288 |
| all_three_enabled | on | on | on | 1.712366 | 0.937500 | 0.062500 | 3185 |


## 결과 해석

표적 분리 재랭커 단독 EF1은 TP53 학습 후 ESR_antago 평가에서 1.138403였고, 해당 baseline은 2.276807였습니다. ESR_antago 학습 후 TP53 평가에서는 재랭커와 baseline이 각각 4.699908, 4.699908였습니다.
이 두 방향의 결과만으로 재랭커가 일반적으로 성능을 높인다고 결론 내리지 않습니다.

Rule of Five 및 PoseBusters는 평가용 휴리스틱이며 도킹 효능 주장으로 해석하지 않습니다.
활성 회수율 손실은 1 - (필터 후 유지된 활성 수 / 완료 도킹 기준 모집단의 활성 수)로 계산합니다.

## 참고 문헌

- [Lipinski et al. 1997](https://pubmed.ncbi.nlm.nih.gov/11259830/)
- [Benet et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4910824/)

Rule of Five 필터는 평가 휴리스틱으로만 보고하며, 도킹 효능의 주장으로 해석하지 않습니다.
