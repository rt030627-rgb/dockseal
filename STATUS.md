# DockSeal Execution Status

- Current Stage: Stage H2 complete; H3 not started
- Active Branch: feat/human-friendly-packs
- Last Verified Commit: `29568f64547a4839e84cd40ecef44c14b1e6a576` (H2 code checkpoint)
- CI Status: GREEN, GitHub Actions run `51598975084` for the H2 code checkpoint
- Blocking Gate: NONE
- Score Rounding Decimals: 2; ROC-AUC rounds pair scores before comparison and gives half credit to ties

## Stage Checklist
- [x] Stage 0: Bootstrap & Hygiene
- [x] Stage 1: Fail-Closed Core Contract
- [x] Stage 2: GitHub Actions CI & Security Gate
- [x] Stage 3: Environment Pinning & Tiny Vertical Slice
- [x] Stage 4: Determinism & Thread-Count Experiment
- [x] Stage 5: Phase 1 Grading (TP53 & ESR_antago)
- [x] Stage 6: Phase 2 Auto-Gate (Worker Pool, Cache, Reranker)
- [x] Stage 7: Release Hygiene & Post-1 Evidence Pack
- [x] Stage H0: Core hardening, local gates, and GitHub Actions run `51594559607`
- [x] Stage H1: Human-readable CSV and RESULT.md export, CI run `51597507622`
- [x] Stage H2: Human-friendly target packs and allowlist-gated execution, CI run `51598975084`
- [ ] Stage H3: Not started

## Stage H0 Completion Record

- H0 completed on base `efa6fc1`; the approved follow-on work is on `feat/human-friendly-packs`. Stages H1 and H2 are complete; H3 remains unstarted.
- Local gates passed: `uv sync --locked`, Ruff lint, 99 tests, runtime license audit for 17 packages, zero silent-exception findings across `src/`, `scripts/`, and `tests/`, zero U+2014 findings, and `git diff --check`.
- The no-em-dash scanner covers `.md`, `.py`, `.yaml`, `.yml`, `.json`, and `.ipynb` files; the final local scan checked 65 files and found zero violations.
- `ruff format --check` remains outside CI. The measured repository state is 31 files to reformat and 16 already formatted, 47 total; no broad formatting pass was applied.
- Wheel validation built `dockseal-0.1.0`, found `dockseal/allowlist.json` in the wheel, and read it successfully through `importlib.resources` after installing the wheel into a temporary target.
- Corrected Null-1(MW) EF1: TP53 `1.726165254237288` (3,259 eligible, 59 eligible actives, cutoff 32, 1 active hit); ESR_antago `0.0` (3,636 eligible, 83 eligible actives, cutoff 36, 0 active hits). Both were recomputed with the H0 metric implementation from the retained Stage 5 outputs.
- Non-raw evidence receipt: `docs/stage5-human-pack-receipt.json`. H0 contracts and known limits: `docs/stage-h0.md`. README entry point: `README.md`.
- The Makefile timeout is `DEMO_TINY_TIMEOUT_S=900`; the previously measured tiny run took 583 seconds. `validate_box_sanity` counts receptor heavy atoms within 6 A of the box center, while the configured box size is 20.0 A per axis. Vina is monkeypatched in the adapter test. Current run manifests are `uncontainerized`, so formal cross-architecture reproducibility remains unverified until a container image digest and ARM64 run are available.
- H0 code checkpoint `7691195f8b11c05c1d59eb956059ccfd2ff2feed` was pushed to this branch. GitHub Actions run `51594559607` passed locked sync, Ruff, 99 unit tests, silent-exception scan, Markdown character scan, and core dependency license audit.

## Stage H1 Completion Record

- H1 code checkpoint `afa44b0ebba9d1493d385e7f78995fc29bd7231b` was pushed to this branch; GitHub Actions run `51597507622` passed.
- `dockseal export-csv --run-dir <dir> [--out <outside-dir>] [--no-bom]` verifies the selected run generation before reading it. It writes `ranking_summary.csv`, `metrics_overview.csv`, `error_breakdown.csv`, and deterministic `RESULT.md` to a separate directory; default CSV encoding is UTF-8 with BOM, and `--no-bom` uses UTF-8.
- Ranking uses `round(score, 2)` and `ligand_id` ascending for ties. The failure summary maps all eight `FailureReason` enum values one-to-one. `RESULT.md` uses only the run manifest timestamp and includes conservation counts, required metrics, excluded-active warning, bias interpretation, and non-efficacy cautions.
- Corrected the ESR_antago source manifest digest to `1f8ca1a5e995dab1f02b3e2b2d8a8e0ecdc32a4686f02b5c1eab3772e9a63210`. Preserved TP53 and ESR_antago source, run, and benchmark manifest/report hashes match the receipt; `tests/test_stage5_receipt.py` checks every receipt SHA-256 field is 64 lowercase hexadecimal characters.
- Local gates passed: `uv sync --locked`, Ruff, 110 tests, runtime license audit for 17 dependencies, zero silent-exception findings, zero U+2014 findings across 68 files, and `git diff --check`.
- Actual exports of the preserved full runs produced 3,409 TP53 rows with 3,259 eligible and 3,908 ESR_antago rows with 3,636 eligible. Repeated exports of each run were byte-identical. Both legacy run manifests emitted the H0 read-only warning and passed artifact-hash and locked-environment verification.

## Stage H2 Completion Record

- H2 code checkpoint `29568f64547a4839e84cd40ecef44c14b1e6a576` was pushed to `feat/human-friendly-packs`; GitHub Actions run `51598975084` passed all CI jobs.
- Added `packs/<target_id>/{pack.yaml,dataset_manifest.json,README.md}` and `PACK_TEMPLATE.md`. TP53 and ESR_antago pack metadata matches the existing owner-approved pins. Large ligand and receptor inputs remain outside the pack and Git.
- `dockseal pack validate <pack_dir>` checks required files, schema, box values, SHA-256 formats, manifest-to-dataset digest, and composite pack digest. It makes no authorization decision. `dockseal run --pack <pack_dir>` uses the packaged core allowlist or an explicit override, requires every `PACK_HASH_FIELDS` pin and `pack_sha256` to match, then checks the actual ligand, receptor PDB, and receptor PDBQT digests before passing configuration to the existing pipeline. No current-working-directory allowlist fallback exists; self-reported `approved` fields do not grant execution.
- H2 tests cover PDB/chain/box/receptor/dataset pin mutations, unlisted targets, self-approval claims, malformed box and digest values, actual ligand-file mismatch, and run-to-pipeline handoff. The handoff test uses a pipeline stub; no full docking run was repeated in H2.
- Local gates passed: `uv sync --locked`, Ruff, 122 tests, runtime license audit for 17 dependencies, zero silent-exception findings across `src/`, `scripts/`, and `tests/`, zero U+2014 findings across 77 scanned files, both pack validations, and `git diff --check`. The wheel test built a wheel, extracted it into a temporary location outside the repository, and loaded its bundled allowlist through `importlib.resources`.
- `PACK_TEMPLATE.md` includes the official Antigravity path **Plugins > Marketplace > Science** for Structural Biology, Chemistry, and Scientific Literature; see [official Marketplace instructions](https://antigravity.google/docs/marketplace/) and [Science shelf overview](https://antigravity.google/use-cases/science/).

## Open Notes / Decisions
- Stage 6 ablation is pre-registered to use the published zero-violation Rule of Five as a target-independent evaluation filter: MW <= 500 Da, HBD <= 5, HBA <= 10, and calculated LogP <= 5. Sources: Lipinski et al. (1997), https://pubmed.ncbi.nlm.nih.gov/11259830/ ; Benet et al. (2016), https://pmc.ncbi.nlm.nih.gov/articles/PMC4910824/ . This is an absorption/permeation-risk heuristic, not a docking-efficacy claim. Active-recall loss is 1 minus the active count retained divided by active count in the completed-docking baseline; failed preparation/docking rows are outside this ablation denominator.
- Stage 6 workers=2 tiny run `/tmp/runs/tiny_p2_1` passed `dockseal verify`: 50 inputs, 50 preparation successes, 50 docking successes, zero preparation/docking failures, and one PoseBusters exclusion. First-pass cache counters were 0 hits and 50 misses. Same-path `--resume` passed `dockseal verify` with 50 hits, 0 misses, and 100% hit rate.
- Fresh workers=1 tiny run `/tmp/runs/tiny_p2_1_workers1` passed `dockseal verify`. `dockseal verify-repro --ref /tmp/runs/tiny_p2_1 --cand /tmp/runs/tiny_p2_1_workers1` passed in the same `linux/amd64` environment: 49 eligible ligands, normalized results/errors/report/pose hashes all match, maximum score delta 0 kcal/mol, EF1 delta 0, and top-1 change 0.
- Full-target split report and JSON: `docs/phase2-evaluation/stage6_report.md` and `docs/phase2-evaluation/stage6_summary.json`. Both directions were evaluated with source-target-only standardization and model fit. All eight PoseBusters x Rule of Five x reranker on/off combinations are reported. Reranker-only EF1 was 1.138403 vs baseline 2.276807 for `TP53->ESR_antago`; both were 4.699908 for `ESR_antago->TP53`. No general reranker gain is claimed.
- Stage 6 local validation passed: Ruff, 83 tests, license audit for 17 runtime dependencies, zero silent-exception violations, zero em-dash violations, and `git diff --check`. Stage 6 code checkpoint `6d3ce7d` passed GitHub Actions run `51576961325`; Stage 6 closed before Stage 7 work.
- Stage 7 evidence pack `docs/post1-evidence.md` classifies six claims as confirmed (#1, #4, #8, #9, #11, #12) and six as unverified (#2, #3, #5, #6, #7, #10). It records the Stage 2 CI log and the Stage 4 and Stage 5 artifact paths.
- Stage 7 gates passed on Python 3.11.16: Ruff, 83 tests, audit of 17 runtime dependencies, zero silent-exception findings, zero em-dash findings, and `git diff --check`. Code commit `bd6fef6` passed GitHub Actions run `51582560428`.
- Four-worker `make demo-tiny` used one Vina CPU thread per worker and completed in 583 seconds. All 50 preparations and dockings succeeded, one ligand was excluded by PoseBusters, and `dockseal verify` passed. Output: `/tmp/dockseal-demo-tiny.Pg8Zgz`; gate log: `/tmp/dockseal_stage7_gates_final.log`.
- Stage 0 validation passed: Ruff, license audit, Markdown em-dash scan, README details markup, and src AST silent-exception scan.
- Stage 0 checkpoint 7aa4626 was validated and pushed.
- Stage 1 validated separate process exit codes and eight ligand failure reasons, default-deny security, manifest schema fields, SQLite WAL schema, and conservation checks. Focused core-contract and CLI checks passed.
- Stage 1 checkpoint 37e4f8d was validated and pushed.
- Stage 2 local checks passed with 20 tests. GitHub Actions run 51373157934 completed successfully for commit 053dc27. Status checkpoint 10af063 was pushed; it updates documentation only.
- Stage 3 allowlists only ESR_antago using official RCSB 3ERT, human ERalpha antagonist OHT pocket, protein chain A, 1.90 A resolution. Box center is the mean of 29 OHT atom coordinates in the official 3ERT PDB; the allowlist pins both prepared receptor hashes.
- Host Python is 3.12.3. A uv-managed Python 3.11.16 installation succeeded for Stage 3.
- Stage 3 dependency trial installed RDKit 2026.9.3, Dimorphite-DL 2.1.0, Meeko 0.7.1, Vina 1.2.7, PoseBusters 0.6.5, SciPy 1.17.1, and PyYAML 6.0.5. scikit-learn remains excluded until Phase 2.
- The initial SciPy/Gemmi license gate was resolved under owner authorization using exact package/version/metadata fingerprints; standalone GPL packages remain blocked. Audit sources: https://meeko.readthedocs.io/en/release-doc/installation.html ; https://pypi.org/project/scipy/1.17.1/ ; https://pypi.org/project/gemmi/0.7.5/ ; https://github.com/project-gemmi/gemmi/blob/master/LICENSE.txt ; https://github.com/scipy/scipy/blob/main/LICENSE.txt
- Stage 3 completed on the pinned Python 3.11.16 environment. The official LIT-PCBA archive SHA-256 is `93467a5b2a51d303ae7a5e84aa66aae7f371e0502adb006d24aa68905b2b9a7d`; official RCSB 3ERT coordinate SHA-256 is `9810b43b6956ef1d85d0e3760a1c24189d58f0ea956820927549b56e7f44b5f3`. Sources: https://drugdesign.unistra.fr/LIT-PCBA/ ; https://www.rcsb.org/structure/3ERT ; https://files.rcsb.org/download/3ERT.pdb
- Tiny run `/tmp/dockseal_tiny` exited 0 and `dockseal verify` passed. Code checkpoint `47cd873` was pushed to `feat/phase1-mvp`. Counts: input 50, prep success 50, prep failure 0, docking success 50, docking failure 0, PoseBusters flagged 1. Four required JSON artifacts and 50 PDBQT/SDF poses were generated; conservation holds. The flagged ligand `active_008_144204498` failed `minimum_distance_to_protein` and is excluded from scoring; 49 records are ranking eligible.
- Tiny-only metrics on those 49 eligible records: EF1 2.0417, EF5 1.0208, ROC-AUC 0.6283, BEDROC alpha 20 0.6852, score/MW Pearson -0.5970, Null-1 MW EF1 2.0417, Null-2 Morgan Tanimoto EF1 0.0. Null-2 evaluates 48 records because its selected known active reference is excluded. These are smoke-benchmark results, not full-target grading.
- Stage 3 local checks passed: Ruff, 51 tests, license audit for 17 runtime dependencies, em-dash scan, silent-exception scan, and lockfile check. Dockerfile build was not run because Docker and Podman are not installed in this sandbox.
- Stage 4 passed on Linux x86_64, Python 3.11.16, Vina 1.2.7, seed 42. CPU1_A reused the Stage 3 run, CPU1_B and CPU4 were new executions; all three `dockseal verify` checks passed with 50 inputs, 50 prep successes, 50 dock successes, and one PoseBusters exclusion.
- CPU1_A and CPU1_B normalized manifests and JSONL matched; normalized JSONL SHA-256 is `3748e5c5c0ca24e9b5571142e33a3a9322a4a54190e26200007e5f2c7cc3b381`. CPU1_A versus CPU4 had 50/50 exact score matches, maximum difference 0 kcal/mol, byte-identical PDBQT and SDF poses 50/50 each, and the same top 1% ligand with zero set changes. Full report: `docs/determinism-report.md`.
- GitHub Actions runs 51387477819 and 51387650406 failed because the pytest console entry point could not import `scripts` in `tests/test_license_audit.py`. Commit `7f300d3` switched the test to file-path module loading. Run 51397537258 passed 50 tests but found runner setuptools 79.0.1 versus `uv.lock` 84.2.1. Commit `9fbc277` pins setuptools 84.2.1 in the CI install step; run 51399489181 passed Ruff, all 51 tests, silent-exception scan, Markdown scan, and license audit.
- Stage 5 full runs used all official T/V records without sampling, `--cpu 4`, seed 42, exhaustiveness 8, and 9 modes. Stage 4 had exact CPU1/CPU4 equality for all 50 test ligands. Interrupted CPU1 partial outputs remain separated and excluded from grading under `/tmp/dockseal_stage5_runs/tp53_cpu1_partial_20261224_0517` and `/tmp/dockseal_stage5_runs/esr_antago_cpu1_partial_20261224_0517`.
- TP53 full run `/tmp/dockseal_stage5_runs/tp53_full` passed `dockseal verify` with 3,409 unique rows and 3,409 SDF/PDBQT pose pairs. It contains 64 active and 3,345 inactive inputs; 3,259 are ranking eligible and 150 are excluded. `errors.jsonl` has 154 entries for 150 unique excluded ligand IDs, all present in the result rows. Metrics: EF1 5.1785, EF5 3.4097, ROC-AUC 0.6454, BEDROC alpha 20 0.1747, score/MW Pearson -0.5682, pre-H0 ascending-MW Null-1 EF1 0.0 (superseded by H0 descending-MW value 1.726165254237288), and Null-2 Morgan Tanimoto EF1 1.7554.
- ESR_antago full run `/tmp/dockseal_stage5_runs/esr_antago_full` passed `dockseal verify` with 3,908 unique rows and 3,907 SDF/PDBQT pose pairs. It contains 88 active and 3,820 inactive inputs; 3,636 are ranking eligible, 271 are flagged, and one preparation failure is recorded. `errors.jsonl` has 285 entries for 272 unique excluded ligand IDs, all present in the result rows. Metrics: EF1 2.4337, EF5 1.6942, ROC-AUC 0.6580, BEDROC alpha 20 0.1305, score/MW Pearson -0.5804, pre-H0 ascending-MW Null-1 EF1 0.0 (superseded by H0 descending-MW value 0.0), and Null-2 Morgan Tanimoto EF1 0.0. The Hard Stop is cleared because EF1 is greater than 1.0 and greater than Null-2.
- Final Stage 5 local checks passed: Ruff, 57 tests, license audit for 17 runtime dependencies, zero silent-exception violations, zero Markdown em-dash violations, JSON notebook validation, full-run `dockseal verify`, input/hash/count/pose/error conservation, and `git diff --check`.
- Run manifests record `linux/amd64`, Python 3.11.16, seed 42, CPU4, exhaustiveness 8, 9 modes, and `container_image_digest=uncontainerized`. The actual ARM64 comparison remains unexecuted; Docker and Podman are unavailable here. `docs/cross-arch-guide.md` and `notebooks/dockseal_colab_cross_check.ipynb` provide the procedure, and no ARM64 result is claimed.
- Stage 5 code checkpoint `8c16264` passed CI run `51565568751`. Final Stage 5 status checkpoint `3acad83` passed CI run `51565847305`. The Stage 6 branch `feat/phase2-parallel-rerank` was created from `3acad83`; that was the Stage 6 implementation phase before the H0 branch.
