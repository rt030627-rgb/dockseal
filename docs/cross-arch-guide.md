# DockSeal Stage 5 cross-architecture guide

## Prepare the identical inputs

Use the same DockSeal commit, `uv.lock`, allowlist, official dataset archive and target configuration on both machines. Download and validate the complete official LIT-PCBA AVE package, then prepare the allowlisted RCSB receptors:

```bash
uv sync --locked
.venv/bin/python scripts/download_litpcba.py
.venv/bin/python scripts/prepare_stage5_targets.py
```

The downloader joins the official `T` and `V` splits for each label without sampling or filtering. Its source manifest pins the archive, each split file and the generated JSONL. The structure preparer reads PDB identifiers, ligand residues, box coordinates, coordinate hashes and receptor hashes only from `allowlist.json`.

## Run on native Linux architectures

Run the same target configuration with four Vina CPU threads per ligand (`--cpu 4`) for Stage 5, the same seed and the same pinned multi-architecture container image. Stage 4 found byte-identical scores and poses for the 50-ligand CPU1/CPU4 comparison. The container manifest digest must be the same on both machines and is recorded through `DOCKSEAL_CONTAINER_DIGEST`.

```bash
export DOCKSEAL_CONTAINER_DIGEST=sha256:<multi-arch-image-manifest-digest>
dockseal run --config configs/tp53_full.yaml --out /tmp/runs/tp53-full --cpu 4
```

Repeat on the other native architecture. Copy both complete run directories to one machine, then verify artifacts and compare:

```bash
dockseal verify --run-dir /tmp/runs/tp53-full-amd64
dockseal verify --run-dir /tmp/runs/tp53-full-arm64
dockseal verify-repro --ref /tmp/runs/tp53-full-amd64 --cand /tmp/runs/tp53-full-arm64
```

Use the same procedure with `configs/esr_antago_full.yaml`. The comparator first verifies both run artifacts, requires matching ligand IDs, labels, statuses, source/input hashes and determinism settings, and only then applies the cross-architecture thresholds.

## Acceptance thresholds

For the same `platform_arch` and environment, normalized ligand results, error log, benchmark report and every pose file must match exactly. Wall-clock `runtime_sec` is omitted from normalized ligand results because it is not a deterministic output; all other result fields are compared.

For `linux/amd64` versus `linux/arm64`, at least 99% of score differences must be at most 0.01 kcal/mol, the maximum difference must be at most 0.05 kcal/mol, no more than one top-1% member may change, and the EF1 delta must be no greater than one active's EF1 increment for the shared eligible population. `verify-repro` prints the observed values and returns nonzero when a threshold is missed.

## Colab notes

Colab can serve as one native execution host when it exposes an ARM64 runtime and can run the pinned multi-architecture container image. If the runtime is `x86_64`, it is not an ARM64 cross-check. A score of zero active hits in the top 1% is a valid benchmark result, not by itself a pipeline error. Preserve complete run directories and manifests when moving them between machines; do not regenerate or edit result rows before verification.

Stage 5's local test suite exercises the comparator with synthetic run directories. The real ARM64 execution is recorded separately in `STATUS.md` and must remain marked unexecuted until a native ARM64 run is available.
