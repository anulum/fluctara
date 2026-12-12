# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Associate release files and component identifiers
"""Bind the two release jobs' checksum manifests to their source inventories.

The release operator supplies the corresponding reviewed checkout and the
directory downloaded from the verified build. Retain the exact inventory bytes
inspected for package identities in the archive.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.release_lifecycle import stable_version
from tools.runtime_sbom import validate_runtime_sbom
from tools.rust_sbom import check_rust_sboms, workspace_members


@dataclass(frozen=True)
class Inventory:
    """Source and artifact identities for a single release.

    Attributes
    ----------
    product : str
        Versioned package URL of the application.
    packages : frozenset[str]
        Component identifiers including crate targets and the application.
    documents : dict[str, bytes]
        Exact inventory and checksum payloads under portable archive names.
    """

    product: str
    packages: frozenset[str]
    documents: dict[str, bytes]


def _verify_files(directory: Path, names: list[str], binding: bytes) -> bytes:
    """Rebuild the manifest using only names derived from the release contract."""
    lines = []
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Expected a nonempty regular distribution: {name}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {name}\n")
    proof = directory / "SBOM.sha256"
    if proof.is_symlink() or not proof.is_file() or proof.read_bytes() != binding:
        raise ValueError("Source inventories disagree with SBOM.sha256")
    lines.append(f"{hashlib.sha256(binding).hexdigest()}  SBOM.sha256\n")
    checksums = directory / "SHA256SUMS"
    if checksums.is_symlink() or not checksums.is_file():
        raise ValueError("Expected a regular SHA256SUMS file")
    manifest = checksums.read_bytes()
    if manifest != "".join(lines).encode():
        raise ValueError("Release files disagree with SHA256SUMS")
    return manifest


def _api_files(version: str, root: Path) -> list[str]:
    """Return the application and native files in the comparison job's byte order."""
    workspace = tomllib.loads((root / "fluctara-rs/Cargo.toml").read_text("utf-8"))
    engine = workspace["workspace"]["package"]["version"]
    stable_version(f"v{engine}")
    abis = ("311", "312", "313", "314", "314t", "315")
    wheels = [
        f"fluctara_python-{engine}-cp{abi.rstrip('t')}-cp{abi}-manylinux_2_39_{arch}.whl"
        for abi in abis
        for arch in ("aarch64", "x86_64")
    ]
    return [
        f"fluctara-{version}-py3-none-any.whl",
        *wheels,
        f"fluctara-{version}.tar.gz",
        f"fluctara_python-{engine}.tar.gz",
    ]


def _component_urls(document: dict[str, Any], scheme: str) -> set[str]:
    """Check each component against its ecosystem and resolve graph references."""
    urls: set[str] = set()
    refs: set[str] = set()
    root = document["metadata"].get("component")
    components = list(document["components"])
    if not components and root is None:
        raise ValueError("Empty component inventory")
    if root is not None:
        components.append(root)
    for item in components:
        name = item["name"].replace("@", "%40")
        expected = f"pkg:{scheme}/{name}@{item['version']}"
        url = item.get("purl")
        if scheme == "cargo" and item["bom-ref"].startswith("path+file:"):
            relative = "." if item is root else f"../{name}"
            expected += f"?download_url=file://{relative}"
        if url != expected:
            raise ValueError(f"Expected component identifier {expected}")
        urls.add(url)
        if item["bom-ref"] in refs:
            raise ValueError("Repeated component reference")
        refs.add(item["bom-ref"])
        for target in item.get("components", []):
            target_url = target.get("purl", "")
            if (
                not target_url.startswith(url + "#src/")
                or target["version"] != item["version"]
                or target["bom-ref"] in refs
            ):
                raise ValueError(f"Invalid crate target in {name}")
            urls.add(target_url)
            refs.add(target["bom-ref"])
    for node in document.get("dependencies", []):
        if not {node["ref"], *node.get("dependsOn", [])} <= refs:
            raise ValueError("Dependency graph contains an unknown reference")
    return urls


def inventory(product: str, tag: str, root: Path, directory: Path) -> Inventory:
    """Verify the release and return its source inventories.

    Parameters
    ----------
    product : str
        Either api or web.
    tag : str
        Stable tag already checked by the lifecycle command.
    root : Path
        Source checkout for this release.
    directory : Path
        Verified distributions and their SHA256SUMS.

    Returns
    -------
    Inventory
        Versioned application, component URLs and original evidence bytes.

    Raises
    ------
    ValueError
        A component, artifact, release version or checksum is inconsistent.
    """
    stable_version(tag)
    version = tag[1:]
    paths: dict[Path, str]
    if product == "api":
        project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
        identifier = f"pkg:pypi/fluctara@{version}"
        if project["name"] != "fluctara" or project["version"] != version:
            raise ValueError("API manifest differs from the release tag")
        base = root / "docs/trust/sbom"
        paths = {base / "fluctara-python-runtime.cdx.json": "pypi"}
        for name in workspace_members(root / "fluctara-rs"):
            paths[base / "rust" / f"{name}.cdx.json"] = "cargo"
        names = _api_files(version, root)
    elif product == "web":
        package = json.loads((root / "package.json").read_bytes())
        identifier = f"pkg:npm/fluctara-app@{version}"
        if package["name"] != "fluctara-app" or package["version"] != version:
            raise ValueError("Web manifest differs from the release tag")
        paths = {root / "config/runtime-sbom.cdx.json": "npm"}
        names = ["fluctara-app-static.tar.gz"]
    else:
        raise ValueError("Unknown release product")

    packages: set[str] = set()
    documents = {}
    hashes = []
    for path, scheme in paths.items():
        data = path.read_bytes()
        doc = json.loads(data)
        if doc["bomFormat"] != "CycloneDX":
            raise ValueError(f"Expected CycloneDX in {path.name}")
        if scheme == "npm" and doc["metadata"]["component"].get("purl") != identifier:
            raise ValueError("The web SBOM does not identify the release")
        packages.update(_component_urls(doc, scheme))
        relative = path.relative_to(root).as_posix()
        hashes.append((relative, hashlib.sha256(data).hexdigest()))
        documents[f"source/{relative}"] = data
    if product == "api":
        errors = validate_runtime_sbom(root).errors + check_rust_sboms(root).errors
        if errors:
            raise ValueError("; ".join(errors))
    binding = "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes)).encode()
    documents["release/SHA256SUMS"] = _verify_files(directory, names, binding)
    documents["release/SBOM.sha256"] = binding
    return Inventory(identifier, frozenset(packages | {identifier}), documents)
