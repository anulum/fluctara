# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Path-Neutral Rust Workspace SBOMs
"""Generate and check the per-crate Rust SBOMs without checkout paths.

``cargo cyclonedx`` names every workspace crate by its ``path+file://`` package
ID, which embeds the absolute checkout directory, and stamps each run with a time
and a random serial number.
The committed SBOMs therefore published an internal path and drifted from
``Cargo.lock`` without any check noticing. ``generate`` runs the pinned generator,
rewrites the checkout prefix to ``path+file://fluctara-rs`` and drops the
timestamp and serial number. ``check`` refuses a committed SBOM that holds an
absolute path, a timestamp or a serial number, was made by another generator
version, names a crate version that ``Cargo.lock`` does not hold, or is missing
for a workspace member. It also compares the dependencies that an SBOM lists for
each workspace crate with those in the crate's manifest.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_RELATIVE_PATH = Path("fluctara-rs")
OUTPUT_RELATIVE_PATH = Path("docs/trust/sbom/rust")
CARGO_CYCLONEDX_VERSION = "0.5.10"
NEUTRAL_WORKSPACE_URI = "path+file://fluctara-rs"

_VERSION_REPORT = re.compile(r"cargo-cyclonedx(?:-cyclonedx)? (\S+)")
_ABSOLUTE_PATH = re.compile(r"file:///|/(?:home|media|mnt|root|Users)/")

Runner = Callable[[list[str], Path], str]


@dataclass(frozen=True)
class RustSbomReport:
    """Result of checking the committed per-crate Rust SBOMs.

    Attributes
    ----------
    errors : tuple[str, ...]
        Every invariant violation found, in file order.
    crates : int
        Number of SBOM files checked.
    components : int
        Number of dependency components checked against ``Cargo.lock``.
    """

    errors: tuple[str, ...]
    crates: int
    components: int

    @property
    def ok(self) -> bool:
        """Return whether every Rust SBOM invariant passed."""
        return not self.errors


def _run(command: list[str], cwd: Path) -> str:
    completed = subprocess.run(command, check=False, capture_output=True, cwd=cwd, text=True)
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"generator command failed: {detail}")
    return completed.stdout


def workspace_members(workspace: Path) -> dict[str, Path]:
    """Return each workspace member's package name and directory.

    Parameters
    ----------
    workspace : Path
        Directory holding the workspace ``Cargo.toml``.

    Returns
    -------
    dict[str, Path]
        Package name to member directory, in manifest order.
    """
    manifest = tomllib.loads((workspace / "Cargo.toml").read_text(encoding="utf-8"))
    members: dict[str, Path] = {}
    for member in manifest["workspace"]["members"]:
        directory = workspace / member
        package = tomllib.loads((directory / "Cargo.toml").read_text(encoding="utf-8"))
        members[package["package"]["name"]] = directory
    return members


def normalise(document: dict[str, Any], workspace: Path) -> dict[str, Any]:
    """Return ``document`` with the checkout prefix neutralised and no run identity.

    Parameters
    ----------
    document : dict[str, Any]
        CycloneDX document as written by ``cargo cyclonedx``.
    workspace : Path
        Absolute workspace directory the generator ran in.

    Returns
    -------
    dict[str, Any]
        A new document whose ``path+file://<workspace>`` references read
        ``path+file://fluctara-rs``, without ``serialNumber`` or a metadata timestamp.
    """
    prefix = f"path+file://{workspace.resolve().as_posix()}"

    def rewrite(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: rewrite(item) for key, item in value.items()}
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        if isinstance(value, str):
            return value.replace(prefix, NEUTRAL_WORKSPACE_URI)
        return value

    result: dict[str, Any] = rewrite(document)
    result.pop("serialNumber", None)
    result.get("metadata", {}).pop("timestamp", None)
    return result


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def _components(components: list[Any]) -> Iterator[dict[str, Any]]:
    for component in components:
        yield component
        yield from _components(component.get("components", []))


def _locked_versions(workspace: Path) -> set[tuple[str, str]]:
    lock = tomllib.loads((workspace / "Cargo.lock").read_text(encoding="utf-8"))
    return {(package["name"], package["version"]) for package in lock["package"]}


def _declared_dependencies(
    directory: Path, shared: dict[str, Any]
) -> tuple[frozenset[str], frozenset[str]]:
    """Return the packages a crate always needs and all that it may need.

    Optional and platform dependencies belong only to the second set. Development
    dependencies belong to neither, because the generator leaves them out.
    """
    manifest = tomllib.loads((directory / "Cargo.toml").read_text(encoding="utf-8"))
    always: set[str] = set()
    possible: set[str] = set()
    for table in (manifest, *manifest.get("target", {}).values()):
        for section in ("dependencies", "build-dependencies"):
            for key, entry in table.get(section, {}).items():
                options = entry if isinstance(entry, dict) else {}
                source = shared.get(key) if options.get("workspace") else options
                package = source.get("package", key) if isinstance(source, dict) else key
                possible.add(package)
                if table is manifest and not options.get("optional"):
                    always.add(package)
    return frozenset(always), frozenset(possible)


def _graph_errors(
    name: str, document: dict[str, Any], declared: dict[str, tuple[frozenset[str], frozenset[str]]]
) -> Iterator[str]:
    root = document.get("metadata", {}).get("component", {})
    names = {
        component.get("bom-ref"): str(component.get("name"))
        for component in (root, *_components(document.get("components", [])))
    }
    listed = {
        entry.get("ref"): {names.get(ref, ref) for ref in entry.get("dependsOn", [])}
        for entry in document.get("dependencies", [])
    }
    for reference, crate in names.items():
        if crate not in declared:
            continue
        always, possible = declared[crate]
        found = listed.get(reference, set())
        for package in sorted(always - found):
            yield f"{name}: {crate} needs {package}, which the SBOM does not list for it"
        for package in sorted(found - possible):
            yield f"{name}: {crate} does not declare {package}, which the SBOM lists for it"


def _check_document(
    name: str, document: Any, locked: set[tuple[str, str]], errors: list[str]
) -> int:
    if not isinstance(document, dict):
        errors.append(f"{name}: the SBOM is not a JSON object")
        return 0
    metadata = document.get("metadata", {})
    if "serialNumber" in document:
        errors.append(f"{name}: serialNumber makes the SBOM irreproducible")
    if "timestamp" in metadata:
        errors.append(f"{name}: metadata.timestamp makes the SBOM irreproducible")
    tools = [tool.get("version") for tool in metadata.get("tools", [])]
    if tools != [CARGO_CYCLONEDX_VERSION]:
        errors.append(f"{name}: generator must be cargo-cyclonedx {CARGO_CYCLONEDX_VERSION}")
    if metadata.get("component", {}).get("name") != name:
        errors.append(f"{name}: metadata.component does not describe crate {name}")
    leaked = sorted({text for text in _strings(document) if _ABSOLUTE_PATH.search(text)})
    if leaked:
        errors.append(f"{name}: absolute path published in {len(leaked)} value(s): {leaked[0]}")
    components = list(_components(document.get("components", [])))
    for component in components:
        pair = (component.get("name"), component.get("version"))
        if pair not in locked:
            errors.append(f"{name}: {pair[0]} {pair[1]} is not in Cargo.lock")
    return len(components)


def check_rust_sboms(repository_root: Path = REPOSITORY_ROOT) -> RustSbomReport:
    """Validate every committed per-crate Rust SBOM against the workspace.

    Parameters
    ----------
    repository_root : Path
        Backend checkout root.

    Returns
    -------
    RustSbomReport
        Errors found and the number of crates and components checked.
    """
    workspace = repository_root / WORKSPACE_RELATIVE_PATH
    output = repository_root / OUTPUT_RELATIVE_PATH
    members = workspace_members(workspace)
    locked = _locked_versions(workspace)
    manifest = tomllib.loads((workspace / "Cargo.toml").read_text(encoding="utf-8"))
    shared = manifest["workspace"].get("dependencies", {})
    declared = {name: _declared_dependencies(path, shared) for name, path in members.items()}
    errors: list[str] = []
    committed = {path.name.removesuffix(".cdx.json") for path in output.glob("*.cdx.json")}
    for extra in sorted(committed - members.keys()):
        errors.append(f"{extra}: SBOM for a crate outside the workspace")
    components = 0
    for name in members:
        path = output / f"{name}.cdx.json"
        if not path.is_file():
            errors.append(f"{name}: SBOM missing for workspace member")
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{name}: invalid JSON ({exc.msg})")
            continue
        components += _check_document(name, document, locked, errors)
        if isinstance(document, dict):
            errors.extend(_graph_errors(name, document, declared))
    return RustSbomReport(tuple(errors), len(members), components)


def generate_rust_sboms(
    repository_root: Path = REPOSITORY_ROOT, runner: Runner = _run
) -> RustSbomReport:
    """Regenerate the per-crate Rust SBOMs with the pinned generator and check them.

    Parameters
    ----------
    repository_root : Path
        Backend checkout root.
    runner : Runner
        Executes one command in a directory and returns its standard output.

    Returns
    -------
    RustSbomReport
        The check of the regenerated, path-neutral SBOMs.

    Raises
    ------
    RuntimeError
        If the generator has another version, fails, or writes no SBOM for a member.
    """
    workspace = (repository_root / WORKSPACE_RELATIVE_PATH).resolve()
    output = repository_root / OUTPUT_RELATIVE_PATH
    report = runner(["cargo", "cyclonedx", "--version"], workspace)
    match = _VERSION_REPORT.search(report)
    if match is None or match.group(1) != CARGO_CYCLONEDX_VERSION:
        raise RuntimeError(f"cargo cyclonedx must report {CARGO_CYCLONEDX_VERSION}: {report!r}")
    runner(["cargo", "cyclonedx", "-f", "json"], workspace)
    for name, directory in workspace_members(workspace).items():
        generated = directory / f"{name}.cdx.json"
        if not generated.is_file():
            raise RuntimeError(f"cargo cyclonedx wrote no SBOM for {name}")
        document = normalise(json.loads(generated.read_text(encoding="utf-8")), workspace)
        target = output / f"{name}.cdx.json"
        target.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8")
        generated.unlink()
    return check_rust_sboms(repository_root)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Rust SBOM generator or its drift check.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command arguments; None reads the process argument list.

    Returns
    -------
    int
        Zero for valid SBOMs, or one for generation or validation failure.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument("command", choices=("check", "generate"))
    args = parser.parse_args(argv)
    try:
        report = (
            generate_rust_sboms(args.root)
            if args.command == "generate"
            else check_rust_sboms(args.root)
        )
    except RuntimeError as exc:
        print(f"Rust SBOM error: {exc}")
        return 1
    if not report.ok:
        for error in report.errors:
            print(f"Rust SBOM error: {error}")
        return 1
    print(f"Rust SBOMs valid: {report.crates} crates, {report.components} components")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
