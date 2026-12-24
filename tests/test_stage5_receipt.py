from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _sha256_values(value: Any):
    if isinstance(value, dict):
        for key, child in value.items():
            if key.endswith("_sha256"):
                yield child
            else:
                yield from _sha256_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from _sha256_values(child)


def test_stage5_receipt_hashes_are_64_lowercase_hex_characters() -> None:
    receipt_path = Path(__file__).resolve().parents[1] / "docs" / "stage5-human-pack-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    hashes = list(_sha256_values(receipt))

    assert len(hashes) == 8
    assert all(isinstance(value, str) and _SHA256.fullmatch(value) for value in hashes)
