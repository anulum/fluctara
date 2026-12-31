# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every machine-readable release record names the same version and identity

"""The release metadata files agree with each other and with the package.

A release bump edits the version in several files. Until this test, only a grep held them
together. Here ``pyproject.toml`` is the source: ``fluctara.__version__``, the Sphinx release,
``CITATION.cff``, ``.zenodo.json`` and ``codemeta.json`` must name its version. ``codemeta.json``
must also carry the citation's identity (name, author ORCID, licence, repository, keywords, DOI)
and the language floors that ``pyproject.toml`` and the Rust workspace declare.
"""

from __future__ import annotations

import ast
import json
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parents[2]


def _pyproject() -> dict[str, Any]:
    """Return the ``[project]`` table of ``pyproject.toml``.

    Returns
    -------
    dict of str to Any
        The table.
    """
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert isinstance(project, dict)
    return project


def _assigned_string(path: Path, name: str) -> str:
    """Return the string a module assigns to ``name`` at top level, without importing it.

    Parameters
    ----------
    path : pathlib.Path
        The Python source file.
    name : str
        The assigned name.

    Returns
    -------
    str
        The assigned literal.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise AssertionError(f"{path} assigns no string to {name}")


def _citation() -> dict[str, Any]:
    """Return the parsed ``CITATION.cff``.

    Returns
    -------
    dict of str to Any
        The citation record.
    """
    data = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _json(name: str) -> dict[str, Any]:
    """Return a parsed JSON file at the repository root.

    Parameters
    ----------
    name : str
        The file name.

    Returns
    -------
    dict of str to Any
        The document.
    """
    data = json.loads((ROOT / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_every_release_record_names_the_package_version() -> None:
    """The six places a release bump edits all name the ``pyproject.toml`` version."""
    version = _pyproject()["version"]
    found = {
        "fluctara.__version__": _assigned_string(ROOT / "src/fluctara/__init__.py", "__version__"),
        "docs/sphinx/conf.py release": _assigned_string(ROOT / "docs/sphinx/conf.py", "release"),
        "CITATION.cff": str(_citation()["version"]),
        ".zenodo.json": _json(".zenodo.json")["version"],
        "codemeta.json": _json("codemeta.json")["version"],
    }
    assert found == dict.fromkeys(found, version)


def test_codemeta_carries_the_citation_identity() -> None:
    """codemeta.json names the software, author, licence, repository, keywords and DOI cited."""
    meta = _json("codemeta.json")
    citation = _citation()
    assert meta["@context"] == "https://doi.org/10.5063/schema/codemeta-2.0"
    assert meta["@type"] == "SoftwareSourceCode"
    assert meta["name"] == citation["title"]
    assert meta["description"] == citation["abstract"]
    assert meta["license"] == f"https://spdx.org/licenses/{citation['license']}"
    assert meta["codeRepository"] == citation["repository-code"]
    assert meta["url"] == citation["url"]
    assert meta["keywords"] == citation["keywords"]
    (author,) = citation["authors"]
    (person,) = meta["author"]
    assert person["@id"] == author["orcid"]
    assert (person["givenName"], person["familyName"]) == (
        author["given-names"],
        author["family-names"],
    )
    assert person["affiliation"]["name"] == author["affiliation"]
    (archive,) = citation["identifiers"]
    assert archive["type"] == "doi"
    assert meta["identifier"] == f"https://doi.org/{archive['value']}"


def test_codemeta_requirements_are_the_declared_language_floors() -> None:
    """The Python and Rust floors in codemeta.json are those the build files declare."""
    python_floor = _pyproject()["requires-python"].removeprefix(">=")
    workspace = tomllib.loads((ROOT / "fluctara-rs/Cargo.toml").read_text(encoding="utf-8"))
    rust_floor = workspace["workspace"]["package"]["rust-version"]
    meta = _json("codemeta.json")
    assert meta["softwareRequirements"] == [f"Python >={python_floor}", f"Rust >={rust_floor}"]
    assert meta["programmingLanguage"] == ["Python", "Rust"]


def test_repository_domain_matches_schemas_and_build_floors() -> None:
    """repository-domain.json and its schema bind every wire schema and build floor."""
    domain = _json("repository-domain.json")
    schema = _json("repository-domain.schema.json")
    meta = _json("codemeta.json")
    python_floor = _pyproject()["requires-python"]
    workspace = tomllib.loads((ROOT / "fluctara-rs/Cargo.toml").read_text(encoding="utf-8"))
    rust_floor = workspace["workspace"]["package"]["rust-version"]

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == "urn:fluctara:fluctara:repository-domain:v1"
    assert schema["additionalProperties"] is False
    assert schema["required"] == sorted(domain)
    assert set(schema["properties"]) == set(domain)

    assert domain["$schema"] == "./repository-domain.schema.json"
    assert domain["schema"] == "fluctara.repository-domain.v1"
    assert domain["owner_group"] == "Fluctara"
    assert domain["repository_name"] == "FLUCTARA"
    assert domain["public_remote"] == meta["codeRepository"]
    assert domain["boundary"] == meta["description"]
    assert domain["biometric_data_third_party_outbound"] == "none"
    privacy_prose = " ".join(
        (ROOT / domain["sources"]["privacy"]).read_text(encoding="utf-8").split()
    )
    assert "Fluctara does **not** share biometric data with third parties." in privacy_prose
    assert domain["tooling_python"] == {"requires_python": python_floor}
    assert domain["tooling_rust"] == {"rust_version": rust_floor}

    live_schemas = sorted(
        f"schemas/{path.name}" for path in (ROOT / "schemas").glob("*.schema.json")
    )
    assert domain["owned_schema_files"] == live_schemas
    for relative in domain["sources"].values():
        assert (ROOT / relative).is_file(), f"missing cited source {relative}"
