# Stage H0: Core hardening

Stage H0 is the only human-pack stage implemented in this checkpoint. H1, H2, and H3 remain unstarted. The detailed recalculation receipt is [stage5-human-pack-receipt.json](stage5-human-pack-receipt.json).

## Manifest integrity

New manifests carry `determinism.manifest_self_digest=sha256_canonical_utf8_lf_v1`. Canonical bytes use UTF-8 without a BOM, sorted keys, `ensure_ascii=True`, compact separators `(",", ":")`, and one final LF. Verification recomputes and checks the manifest sidecar before checking hashes of the individual run artifacts. A new-format manifest without its sidecar fails verification.

A pre-H0 manifest without the self-digest marker is handled in an explicit legacy warning path. The verifier checks the legacy artifact hashes and does not rewrite the run. The local sidecar detects accidental corruption and partial changes, but it does not protect against an attacker who can recompute both the manifest and its sidecar.

## Generation-based writes and resume

Run outputs are written under `.dockseal_generations/gen-<32 lowercase hex>` and published by replacing one `.dockseal_active` symlink after the generation is complete. Core artifacts and directories are fsynced before promotion. Consumers resolve the active generation rather than reading replaceable per-file aliases. An interrupted promotion can leave an inactive generation; stale pointer temporary links are validated and removed on a later resume.

Resume copies the previous SQLite database with SQLite's backup API and does not delete the previous poses or core outputs before the next generation is ready. Ligand preprocessing is performed again; only Vina docking work that is satisfied by the resume cache is skipped. The `previous_run_ids` duplicate check is corrected.

## Metric contracts and Stage 5 recalculation

Null-1 ranks eligible records by molecular weight descending, then `ligand_id` ascending. EF1 uses `max(1, floor(0.01 * n))` records. ROC-AUC compares scores after rounding each score to two decimal places and awards half credit for rounded ties. This makes its scoring basis consistent with the documented ranking precision.

The H0 implementation's `_validate_and_rank` and `_null_1_mw` functions were applied to the retained Stage 5 outputs:

| Target | Input records | Eligible | Eligible actives | EF1 cutoff | Top active hits | Null-1 MW EF1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TP53 | 3,409 | 3,259 | 59 | 32 | 1 | 1.726165254237288 |
| ESR_antago | 3,908 | 3,636 | 83 | 36 | 0 | 0.0 |

These are ranking diagnostics on the benchmark inputs. They do not establish biological activity, drug efficacy, toxicity, or clinical outcomes. The receipt records summary counts and digests only; raw LIT-PCBA, ZINC, Enamine, structures, poses, and ligand identifiers are not included.

## Allowlist and package behavior

The default allowlist is bundled as `dockseal/allowlist.json` and loaded as a package resource, making it available from a built wheel outside the repository working directory. `DOCKSEAL_ALLOWLIST` and an explicit CLI `--allowlist` can select an alternate file. There is no current-working-directory fallback. An approved entry pins target and PDB identity, chain, box center and size, receptor SHA-256, and dataset SHA-256 as a combined pack digest. The configured box size is 20.0 A per axis.

`validate_box_sanity` counts receptor heavy atoms within 6 A of the docking box center. It does not test ligand padding. The 4-OHT and PoseBusters flagged-ligand context remains a separate review note; H0 does not change those classifications or treat them as efficacy evidence.

## CI, hygiene, and measured limits

CI installs the locked environment with `uv sync --locked`; pytest and Ruff are pinned in the dev group. The local H0 gates passed with 99 tests, Ruff lint, the 17-package runtime license audit, zero silent-exception findings across `src/`, `scripts/`, and `tests/`, zero U+2014 findings, and `git diff --check`. The em-dash scanner covers `.md`, `.py`, `.yaml`, `.yml`, `.json`, and `.ipynb` repository files, excluding VCS, build, cache, and raw data directories.

`ruff format --check` is not a CI gate. The measured current result is 31 files to reformat and 16 already formatted, 47 files total. No broad formatting pass was applied.

`DEMO_TINY_TIMEOUT_S` defaults to 900 seconds in the Makefile; the prior measured `make demo-tiny` run completed in 583 seconds. The CI adapter test monkeypatches Vina, so that test does not represent a native Vina executable integration run. Current full-run manifests are `uncontainerized`; `repro.py` requires a `sha256:` container image digest for formal cross-architecture checks. Container and ARM64 checks remain unverified until run in those environments.

The wheel check built `dockseal-0.1.0`, confirmed `dockseal/allowlist.json` is included, installed the wheel into a temporary target, and read the resource with `importlib.resources`.
