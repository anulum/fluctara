# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible Python Runtime SBOM
"""Generate and validate the hash-pinned Python 3.12 runtime SBOM."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
LOCK_RELATIVE_PATH = Path("docs/trust/sbom/requirements-runtime-py3.12.txt")
SBOM_RELATIVE_PATH = Path("docs/trust/sbom/fluctara-python-runtime.cdx.json")
PYTHON_VERSION = "3.12"
UV_VERSION = "0.12.23"
CYCLONEDX_VERSION = "7.5.0"
CYCLONEDX_LIBRARY_VERSION = "11.12.0"
CYCLONEDX_SPEC_VERSION = "1.6"

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")
_PIN_PATTERN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\]+)(?:\s+\\)?$")
_HASH_PATTERN = re.compile(r"--hash=sha256:([0-9a-f]{64})(?:\s+\\)?$")
_NORMALISE_PATTERN = re.compile(r"[-_.]+")


@dataclass(frozen=True)
class RuntimeSbomReport:
    """Result of validating the runtime lock and its CycloneDX representation.

    Attributes
    ----------
    packages : int
        Number of distinct pinned runtime packages read from the lock.
    direct_dependencies : int
        Number of runtime dependencies declared in the project's base and all extra.
    errors : tuple[str, ...]
        Manifest, lock, provenance or inventory failures retained by the validator.
    """

    packages: int
    direct_dependencies: int
    errors: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Return whether every runtime SBOM invariant passed."""
        return not self.errors


@dataclass(frozen=True)
class _LockedPackage:
    version: str
    hashes: frozenset[str]


def _normalise_name(name: str) -> str:
    return _NORMALISE_PATTERN.sub("-", name).lower()


def _runtime_dependency_names(pyproject_path: Path) -> tuple[set[str], list[str]]:
    errors: list[str] = []
    try:
        document = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        project = cast(dict[str, Any], document["project"])
        declarations = list(cast(list[str], project["dependencies"]))
        optional = cast(dict[str, list[str]], project["optional-dependencies"])
        declarations.extend(optional["all"])
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        return set(), [f"cannot read runtime dependencies from {pyproject_path}: {exc}"]

    names: set[str] = set()
    for declaration in declarations:
        match = _NAME_PATTERN.match(declaration)
        if match is None:
            errors.append(f"invalid runtime dependency declaration: {declaration!r}")
            continue
        names.add(_normalise_name(match.group()))
    return names, errors


def _locked_packages(lock_path: Path) -> tuple[dict[str, _LockedPackage], list[str]]:
    try:
        lines = lock_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return {}, [f"cannot read runtime lock {lock_path}: {exc}"]

    packages: dict[str, _LockedPackage] = {}
    errors: list[str] = []
    index = 0
    while index < len(lines):
        pin = _PIN_PATTERN.match(lines[index])
        if pin is None:
            index += 1
            continue
        name = _normalise_name(pin.group(1))
        version = pin.group(2)
        hashes: set[str] = set()
        index += 1
        while index < len(lines) and _PIN_PATTERN.match(lines[index]) is None:
            hash_match = _HASH_PATTERN.search(lines[index].strip())
            if hash_match is not None:
                hashes.add(hash_match.group(1))
            index += 1
        if name in packages:
            errors.append(f"duplicate package in runtime lock: {name}")
        elif not hashes:
            errors.append(f"runtime lock package has no SHA-256 hashes: {name}")
        else:
            packages[name] = _LockedPackage(version, frozenset(hashes))
    if not packages:
        errors.append("runtime lock contains no pinned packages")
    return packages, errors


def _object(value: object, label: str, errors: list[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        errors.append(f"{label} must be an object")
        return {}
    return cast(dict[str, Any], value)


def _list(value: object, label: str, errors: list[str]) -> list[Any]:
    if not isinstance(value, list):
        errors.append(f"{label} must be an array")
        return []
    return value


def _component_hashes(component: dict[str, Any]) -> frozenset[str]:
    hashes: set[str] = set()
    for reference_value in component.get("externalReferences", []):
        if not isinstance(reference_value, dict):
            continue
        reference = cast(dict[str, Any], reference_value)
        for hash_value in reference.get("hashes", []):
            if not isinstance(hash_value, dict):
                continue
            digest = cast(dict[str, Any], hash_value)
            if digest.get("alg") == "SHA-256" and isinstance(digest.get("content"), str):
                hashes.add(cast(str, digest["content"]))
    return frozenset(hashes)


def _validate_metadata(document: dict[str, Any], errors: list[str]) -> None:
    if "serialNumber" in document:
        errors.append("reproducible SBOM must omit serialNumber")
    metadata = _object(document.get("metadata"), "metadata", errors)
    if "timestamp" in metadata:
        errors.append("reproducible SBOM must omit metadata.timestamp")
    properties = _list(metadata.get("properties"), "metadata.properties", errors)
    reproducible = any(
        isinstance(value, dict)
        and value.get("name") == "cdx:reproducible"
        and value.get("value") == "true"
        for value in properties
    )
    if not reproducible:
        errors.append("metadata must declare cdx:reproducible=true")

    tools = _object(metadata.get("tools"), "metadata.tools", errors)
    components = _list(tools.get("components"), "metadata.tools.components", errors)
    versions = {
        str(value.get("name")): str(value.get("version"))
        for value in components
        if isinstance(value, dict)
    }
    expected = {
        "cyclonedx-py": CYCLONEDX_VERSION,
        "cyclonedx-python-lib": CYCLONEDX_LIBRARY_VERSION,
    }
    for name, version in expected.items():
        if versions.get(name) != version:
            errors.append(f"SBOM generator {name} must be version {version}")


def _validate_components(
    document: dict[str, Any],
    locked: dict[str, _LockedPackage],
    errors: list[str],
) -> None:
    component_values = _list(document.get("components"), "components", errors)
    represented: dict[str, str] = {}
    references: set[str] = set()
    for index, value in enumerate(component_values):
        component = _object(value, f"components[{index}]", errors)
        raw_name = component.get("name")
        raw_version = component.get("version")
        reference = component.get("bom-ref")
        purl = component.get("purl")
        if not isinstance(raw_name, str) or not isinstance(raw_version, str):
            errors.append(f"components[{index}] must have string name and version")
            continue
        name = _normalise_name(raw_name)
        if name in represented:
            errors.append(f"duplicate SBOM component: {name}")
        represented[name] = raw_version
        if not isinstance(reference, str) or not reference:
            errors.append(f"SBOM component has no bom-ref: {name}")
        elif reference in references:
            errors.append(f"duplicate SBOM bom-ref: {reference}")
        else:
            references.add(reference)
        expected_purl = f"pkg:pypi/{raw_name}@{raw_version}"
        if purl != expected_purl:
            errors.append(f"SBOM component has unexpected purl: {name}")
        package = locked.get(name)
        if package is not None and _component_hashes(component) != package.hashes:
            errors.append(f"SBOM hashes do not match runtime lock: {name}")

    locked_versions = {name: package.version for name, package in locked.items()}
    for name in sorted(locked_versions.keys() - represented.keys()):
        errors.append(f"runtime lock package missing from SBOM: {name}")
    for name in sorted(represented.keys() - locked_versions.keys()):
        errors.append(f"SBOM component missing from runtime lock: {name}")
    for name in sorted(locked_versions.keys() & represented.keys()):
        if locked_versions[name] != represented[name]:
            errors.append(f"SBOM version does not match runtime lock: {name}")

    dependency_values = _list(document.get("dependencies"), "dependencies", errors)
    dependency_references: set[str] = set()
    for index, value in enumerate(dependency_values):
        dependency = _object(value, f"dependencies[{index}]", errors)
        reference = dependency.get("ref")
        if not isinstance(reference, str) or not reference:
            errors.append(f"dependencies[{index}] must have a non-empty ref")
        elif reference in dependency_references:
            errors.append(f"duplicate dependency ref: {reference}")
        else:
            dependency_references.add(reference)
    if dependency_references != references:
        errors.append("dependency refs must exactly match component bom-refs")


def validate_runtime_sbom(
    repository_root: Path = REPOSITORY_ROOT,
    *,
    lock_path: Path | None = None,
    sbom_path: Path | None = None,
) -> RuntimeSbomReport:
    """Validate dependency declarations, the hash lock, and CycloneDX parity.

    Parameters
    ----------
    repository_root : Path
        Repository containing the dependency manifest and default inventory paths.
    lock_path : Path or None
        Candidate hash lock; None selects the committed runtime lock.
    sbom_path : Path or None
        Candidate inventory; None selects the committed CycloneDX document.

    Returns
    -------
    RuntimeSbomReport
        Package counts and all detected consistency or provenance failures.
    """
    pyproject_path = repository_root / "pyproject.toml"
    selected_lock = lock_path or repository_root / LOCK_RELATIVE_PATH
    selected_sbom = sbom_path or repository_root / SBOM_RELATIVE_PATH
    direct, errors = _runtime_dependency_names(pyproject_path)
    locked, lock_errors = _locked_packages(selected_lock)
    errors.extend(lock_errors)
    for name in sorted(direct - locked.keys()):
        errors.append(f"direct runtime dependency missing from lock: {name}")

    try:
        loaded = json.loads(selected_sbom.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"cannot read CycloneDX SBOM {selected_sbom}: {exc}")
        return RuntimeSbomReport(len(locked), len(direct), tuple(errors))
    document = _object(loaded, "CycloneDX document", errors)
    if document.get("bomFormat") != "CycloneDX":
        errors.append("SBOM bomFormat must be CycloneDX")
    if document.get("specVersion") != CYCLONEDX_SPEC_VERSION:
        errors.append(f"SBOM specVersion must be {CYCLONEDX_SPEC_VERSION}")
    _validate_metadata(document, errors)
    _validate_components(document, locked, errors)
    return RuntimeSbomReport(len(locked), len(direct), tuple(errors))


def _tool_version(executable: Path, argument: str) -> str:
    completed = subprocess.run(
        [str(executable), argument],
        check=False,
        capture_output=True,
        cwd=executable.parents[2],
        text=True,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"cannot execute {executable}: {completed.stderr.strip()}")
    return completed.stdout.strip()


def _require_generator_tools(repository_root: Path) -> tuple[Path, Path]:
    uv = repository_root / ".venv/bin/uv"
    cyclonedx = repository_root / ".venv/bin/cyclonedx-py"
    for executable in (uv, cyclonedx):
        if not executable.is_file():
            raise RuntimeError(
                f"missing project-local generator {executable}; install the pinned tools from "
                "docs/trust/sbom/README.md"
            )
    uv_report = _tool_version(uv, "--version")
    if re.fullmatch(rf"uv {re.escape(UV_VERSION)}(?: \([^)]+\))?", uv_report) is None:
        raise RuntimeError(f"{uv} must report uv {UV_VERSION}")
    if _tool_version(cyclonedx, "--version") != CYCLONEDX_VERSION:
        raise RuntimeError(f"{cyclonedx} must report {CYCLONEDX_VERSION}")
    return uv, cyclonedx


def _run(command: list[str], repository_root: Path) -> None:
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        cwd=repository_root,
        text=True,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"generator command failed: {detail}")


def _normalise_lock_header(contents: str) -> str:
    lines = contents.splitlines()
    if len(lines) < 2 or not lines[0].startswith("# This file was autogenerated by uv"):
        raise RuntimeError("uv output is missing its provenance header")
    lines[1] = (
        "#    uv pip compile pyproject.toml --extra all --generate-hashes "
        f"--python-version {PYTHON_VERSION} --output-file {LOCK_RELATIVE_PATH.as_posix()}"
    )
    return "\n".join(lines) + "\n"


def generate_runtime_sbom(repository_root: Path = REPOSITORY_ROOT) -> RuntimeSbomReport:
    """Regenerate both artefacts with pinned local tools and validate before writing.

    Parameters
    ----------
    repository_root : Path
        Repository whose manifest, local generators and committed outputs are used.

    Returns
    -------
    RuntimeSbomReport
        Successful validation of the resolved hash lock and generated inventory.

    Raises
    ------
    RuntimeError
        A declared generator is absent, its version or command fails, or either
        candidate violates the inventory contract before replacement.
    """
    uv, cyclonedx = _require_generator_tools(repository_root)
    with tempfile.TemporaryDirectory(prefix="fluctara-runtime-sbom-") as temporary:
        directory = Path(temporary)
        candidate_lock = directory / LOCK_RELATIVE_PATH.name
        candidate_sbom = directory / SBOM_RELATIVE_PATH.name
        _run(
            [
                str(uv),
                "pip",
                "compile",
                "pyproject.toml",
                "--extra",
                "all",
                "--generate-hashes",
                "--python-version",
                PYTHON_VERSION,
                "--output-file",
                str(candidate_lock),
            ],
            repository_root,
        )
        candidate_lock.write_text(
            _normalise_lock_header(candidate_lock.read_text(encoding="utf-8")),
            encoding="utf-8",
        )
        _run(
            [
                str(cyclonedx),
                "requirements",
                str(candidate_lock),
                "--spec-version",
                CYCLONEDX_SPEC_VERSION,
                "--output-format",
                "JSON",
                "--output-reproducible",
                "--output-file",
                str(candidate_sbom),
            ],
            repository_root,
        )
        report = validate_runtime_sbom(
            repository_root, lock_path=candidate_lock, sbom_path=candidate_sbom
        )
        if not report.ok:
            detail = "\n".join(report.errors)
            raise RuntimeError(f"generated runtime SBOM failed validation:\n{detail}")
        (repository_root / LOCK_RELATIVE_PATH).write_bytes(candidate_lock.read_bytes())
        (repository_root / SBOM_RELATIVE_PATH).write_bytes(candidate_sbom.read_bytes())
        return report


def main(argv: Sequence[str] | None = None) -> int:
    """Run the checked runtime SBOM generator or its drift validator.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command arguments; None reads the process argument list.

    Returns
    -------
    int
        Zero for a valid inventory, or one for generation or validation failure.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument("command", choices=("check", "generate"))
    args = parser.parse_args(argv)
    try:
        report = (
            generate_runtime_sbom(args.root)
            if args.command == "generate"
            else validate_runtime_sbom(args.root)
        )
    except RuntimeError as exc:
        print(f"runtime SBOM error: {exc}")
        return 1
    if not report.ok:
        for error in report.errors:
            print(f"runtime SBOM error: {error}")
        return 1
    print(
        f"runtime SBOM valid: {report.packages} packages, "
        f"{report.direct_dependencies} direct dependencies"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
