from __future__ import annotations

import importlib.util
from importlib.metadata import distribution
from pathlib import Path

_AUDIT_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_licenses.py"
_AUDIT_SPEC = importlib.util.spec_from_file_location("dockseal_audit_licenses", _AUDIT_SCRIPT)
if _AUDIT_SPEC is None or _AUDIT_SPEC.loader is None:
    raise ImportError(f"Cannot load license audit module from {_AUDIT_SCRIPT}")
_AUDIT_MODULE = importlib.util.module_from_spec(_AUDIT_SPEC)
_AUDIT_SPEC.loader.exec_module(_AUDIT_MODULE)
license_allowed = _AUDIT_MODULE.license_allowed
normalized_license = _AUDIT_MODULE.normalized_license
package_license_decision = _AUDIT_MODULE.package_license_decision


def test_pinned_scipy_and_gemmi_metadata_match_narrow_exceptions() -> None:
    for name in ("scipy", "gemmi"):
        package = distribution(name)
        allowed, detail = package_license_decision(
            name,
            package.version,
            normalized_license(package.metadata),
        )
        assert allowed
        assert detail.startswith("explicit package/version exception:")


def test_scipy_exception_rejects_other_versions_and_changed_metadata() -> None:
    package = distribution("scipy")
    metadata = normalized_license(package.metadata)

    assert not package_license_decision("scipy", "1.17.2", metadata)[0]
    assert not package_license_decision("scipy", "1.17.1", metadata + " GPL-3.0-only")[0]


def test_gemmi_exception_rejects_other_versions_and_changed_metadata() -> None:
    package = distribution("gemmi")
    metadata = normalized_license(package.metadata)

    assert not package_license_decision("gemmi", "0.7.4", metadata)[0]
    assert not package_license_decision("gemmi", "0.7.5", metadata + " GPL-3.0-only")[0]


def test_standalone_gpl_dependencies_remain_blocked() -> None:
    assert not license_allowed("GPL-3.0")
    assert not package_license_decision("molscrub", "0.3.2", "GPL-3.0")[0]
    assert not package_license_decision("openbabel", "3.1.1", "GPL-2.0")[0]
