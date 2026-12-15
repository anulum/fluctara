# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional test-lane extras guard tests
"""Guard optional test-lane extras, CI lock wiring and lazy runtime imports."""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
import tomllib
from typing import Any, cast

from tools import audit_ci_workflow_modularity as modularity
from tools import ci_workflow_inventory as inventory

ROOT = inventory.REPOSITORY_ROOT
SUPPORTED_PYTHONS = ("3.14", "3.15")
OPTIONAL_EXTRA_LOCKS: dict[str, str] = {
    "hdf5": "h5py",
    "parquet": "pyarrow",
}
_SHA256_HASH_RE = re.compile(r"--hash=sha256:[0-9a-f]{64}\b")


def _job_script(job_id: str) -> str:
    """Return the raw YAML block for one CI job."""
    return modularity._job_text(inventory.workflow_path_for_job(job_id), job_id)


def test_optional_test_extras_are_importable() -> None:
    """Optional HDF5 and Parquet libraries must be importable in every planned test lane."""
    h5py: Any = importlib.import_module("h5py")
    pyarrow: Any = importlib.import_module("pyarrow")
    parquet: Any = importlib.import_module("pyarrow.parquet")

    assert callable(h5py.File)
    assert hasattr(pyarrow, "Table")
    assert callable(parquet.write_table)
    assert callable(parquet.read_table)


def test_optional_extra_locks_are_hash_pinned_declared_and_licensed() -> None:
    """Every supported Python must have hash-pinned, declared and REUSE-annotated extra locks."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = cast(dict[str, list[str]], pyproject["project"]["optional-dependencies"])
    reuse_config = tomllib.loads((ROOT / "REUSE.toml").read_text(encoding="utf-8"))
    annotated_paths = {
        path
        for annotation in reuse_config.get("annotations", [])
        for path in annotation.get("path", [])
    }

    for extra_name, distribution in OPTIONAL_EXTRA_LOCKS.items():
        assert extra_name in extras
        assert any(spec.startswith(distribution) for spec in extras[extra_name])
        for python_minor in SUPPORTED_PYTHONS:
            lock_name = f"requirements-ci-{extra_name}-py{python_minor}.txt"
            lock_path = ROOT / lock_name
            assert lock_path.is_file(), f"missing optional-extra lock: {lock_name}"
            text = lock_path.read_text(encoding="utf-8")
            assert re.search(rf"^{re.escape(distribution)}==[^\s\\]+", text, re.MULTILINE)
            assert _SHA256_HASH_RE.search(text), f"{lock_name} is missing SHA-256 hashes"
            assert lock_name in annotated_paths, f"{lock_name} missing from REUSE.toml"


def test_every_planned_suite_lane_installs_optional_extra_locks() -> None:
    """Every CI lane running the shard-planned suite must install both optional-extra locks."""
    expected_by_job: dict[str, tuple[str, ...]] = {
        "python": (
            "pip install --require-hashes --no-deps "
            "-r requirements-ci-hdf5-build-py${{ matrix.lock-python }}.txt",
            "pip install --require-hashes --no-deps --no-build-isolation \\\n"
            "            -r requirements-ci-hdf5-py${{ matrix.lock-python }}.txt",
            "pip install --require-hashes --no-deps "
            "-r requirements-ci-parquet-py${{ matrix.lock-python }}.txt",
        ),
        "coverage": (
            "pip install --require-hashes --no-deps -r requirements-ci-hdf5-py3.14.txt",
            "pip install --require-hashes --no-deps -r requirements-ci-parquet-py3.14.txt",
        ),
        "python-with-rust": (
            "pip install --require-hashes --no-deps -r requirements-ci-hdf5-py3.14.txt",
            "pip install --require-hashes --no-deps -r requirements-ci-parquet-py3.14.txt",
        ),
        "python-with-rust-suite": (
            "pip install --require-hashes --no-deps -r requirements-ci-hdf5-py3.14.txt",
            "pip install --require-hashes --no-deps -r requirements-ci-parquet-py3.14.txt",
        ),
    }

    for job_id, required_lines in expected_by_job.items():
        script = _job_script(job_id)
        for line in required_lines:
            assert line in script, f"CI job {job_id} is missing: {line}"


def test_production_runtime_stays_without_optional_extras_and_app_imports_lazily() -> None:
    """Production runtime locks stay without h5py and pyarrow, and create_app() imports lazily."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = cast(dict[str, Any], pyproject["project"])
    runtime_specs = [
        *cast(list[str], project["dependencies"]),
        *cast(dict[str, list[str]], project["optional-dependencies"])["all"],
    ]
    runtime_lock = (ROOT / "docs/trust/sbom/requirements-runtime-py3.14.txt").read_text(
        encoding="utf-8"
    )

    for distribution in OPTIONAL_EXTRA_LOCKS.values():
        assert all(not spec.lower().startswith(distribution) for spec in runtime_specs)
        assert not re.search(
            rf"^{re.escape(distribution)}==",
            runtime_lock,
            flags=re.MULTILINE | re.IGNORECASE,
        )

    probe = """
import sys

class _BlockOptionalExtras:
    def find_spec(self, fullname, path=None, target=None):
        top = fullname.split(".", 1)[0]
        if top in {"h5py", "pyarrow"}:
            raise ModuleNotFoundError(f"blocked optional extra: {fullname}")
        return None

sys.meta_path.insert(0, _BlockOptionalExtras())

import fluctara.research
import fluctara.research.bids_telemetry
import fluctara.research.bids_validation
import fluctara.research.export
from fluctara.server import create_app

app = create_app()
assert app is not None
assert fluctara.research.export.ResearchExporter().available_formats() == [
    "csv",
    "json",
    "hdf5_fallback",
]
"""
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_research_optional_extra_tests_have_no_conditional_skips() -> None:
    """Research telemetry and export tests must not disguise missing extras as skips."""
    forbidden_patterns = (
        # Assembled so that this guard does not itself spell a skip marker.
        "pytest." + "importor" + "skip",
        "@pytest.mark." + "skip" + "if",
        "has_pyarrow",
        "has_h5py",
        "has_pa",
        "has_h5",
    )
    targets = (
        ROOT / "tests/unit/test_bids_telemetry.py",
        ROOT / "tests/unit/test_bids_validation.py",
        ROOT / "tests/unit/test_research_export.py",
    )
    for target in targets:
        source = target.read_text(encoding="utf-8")
        for token in forbidden_patterns:
            assert token not in source, f"{target.name} still contains conditional skip {token!r}"
