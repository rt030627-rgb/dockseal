from __future__ import annotations

import pytest

from dockseal import cli
from dockseal.cache import CacheCorruptError
from dockseal.exit_codes import FailureReason, ProcessExitCode
from dockseal.logging_io import ConservationError, assert_conservation, process_exit_code
from dockseal.manifest import EnvironmentMismatchError, verify_lockfile_versions


def test_process_codes_and_record_failures_are_separate_enums() -> None:
    assert {int(code) for code in ProcessExitCode} == {0, 10, 11, 12, 50, 70}
    assert len(FailureReason) == 8
    assert not set(ProcessExitCode).intersection(FailureReason)


def test_input_with_no_success_returns_all_ligands_failed() -> None:
    assert process_exit_code(10, 0) == ProcessExitCode.ALL_LIGANDS_FAILED


def test_balanced_counts_are_accepted() -> None:
    assert_conservation(input_n=10, prep_ok=8, prep_fail=2, dock_ok=7, dock_fail=1)


def test_preparation_count_imbalance_is_rejected() -> None:
    with pytest.raises(ConservationError):
        assert_conservation(input_n=10, prep_ok=8, prep_fail=1, dock_ok=8, dock_fail=0)


def test_docking_count_imbalance_is_rejected() -> None:
    with pytest.raises(ConservationError):
        assert_conservation(input_n=10, prep_ok=8, prep_fail=2, dock_ok=7, dock_fail=0)


def test_lockfile_version_mismatch_is_rejected() -> None:
    with pytest.raises(EnvironmentMismatchError):
        verify_lockfile_versions({"vina": "1.0"}, {"vina": "2.0"})


def test_environment_mismatch_maps_to_process_exit_12(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject_environment(run_dir: object) -> int:
        raise EnvironmentMismatchError("mock lockfile mismatch")

    monkeypatch.setattr(cli, "verify_run_directory", reject_environment)
    assert cli.main(["verify", "--run-dir", "."]) == int(ProcessExitCode.ENVIRONMENT_MISMATCH)


def test_run_parser_exposes_workers_and_resume() -> None:
    args = cli.build_parser().parse_args(
        ["run", "--config", "configs/tiny.yaml", "--out", "/tmp/run", "--workers", "2", "--resume"]
    )
    assert args.workers == 2
    assert args.resume is True


def test_cache_corruption_maps_to_process_exit_50(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject_cache(*args: object, **kwargs: object) -> int:
        raise CacheCorruptError("cache checksum mismatch")

    monkeypatch.setattr(cli, "run_preflight", reject_cache)
    assert cli.main(["run", "--config", "configs/tiny.yaml", "--out", "/tmp/run"]) == int(
        ProcessExitCode.CACHE_CORRUPT
    )
