"""Process-level exit codes and ligand-level failure reasons."""

from enum import IntEnum, StrEnum


class ProcessExitCode(IntEnum):
    """Exit codes for a complete DockSeal process invocation."""

    OK = 0
    SECURITY_DENIED = 10
    CONFIG_INVALID = 11
    ENVIRONMENT_MISMATCH = 12
    CACHE_CORRUPT = 50
    ALL_LIGANDS_FAILED = 70


class FailureReason(StrEnum):
    """Per-ligand failure reasons stored in result records and errors.jsonl."""

    LIGAND_SMILES_INVALID = "LIGAND_SMILES_INVALID"
    LIGAND_PROTONATION_FAILED = "LIGAND_PROTONATION_FAILED"
    LIGAND_3D_EMBED_FAILED = "LIGAND_3D_EMBED_FAILED"
    PDBQT_CONVERT_FAILED = "PDBQT_CONVERT_FAILED"
    DOCKING_TIMEOUT = "DOCKING_TIMEOUT"
    DOCKING_EMPTY_OUTPUT = "DOCKING_EMPTY_OUTPUT"
    POCKET_SANITY_FAILED = "POCKET_SANITY_FAILED"
    POSEBUSTERS_FAILED = "POSEBUSTERS_FAILED"
