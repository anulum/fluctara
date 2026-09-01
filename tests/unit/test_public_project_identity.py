# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Project Identity Tests
"""Keep public brand descriptions factual without erasing technical vocabulary."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, cast

import fluctara

ROOT = Path(__file__).parents[2]
SHORT_IDENTITY = "Rust-first SCPN audio engine with biometric feedback and Python"
PUBLIC_TEXT_PATHS = (
    Path(".zenodo.json"),
    Path("ARCHITECTURE.md"),
    Path("CITATION.cff"),
    Path("LICENSE"),
    Path("README.md"),
    Path("docs/sphinx/conf.py"),
    Path("docs/sphinx/index.rst"),
    Path("pyproject.toml"),
    Path("src/fluctara/__init__.py"),
    Path("src/fluctara/api/v1/mobilepwacompat.py"),
    Path("src/fluctara/cli.py"),
    Path("src/fluctara/server.py"),
)


def test_machine_readable_identity_is_canonical() -> None:
    """Package and archive metadata expose the accepted short identity."""

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = cast(dict[str, Any], pyproject["project"])
    assert project["description"] == SHORT_IDENTITY

    zenodo = json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8"))
    assert zenodo["title"] == "Fluctara: Rust-First SCPN Audio Engine"
    assert zenodo["description"].startswith(SHORT_IDENTITY)
    assert fluctara.__doc__ == f"Fluctara — {SHORT_IDENTITY}."


def test_retired_brand_claim_is_absent_from_public_identity_owner() -> None:
    """The old marketing label cannot re-enter a public brand description."""

    retired = ("consciousness-grade", "audio entrainment engine")
    for relative_path in PUBLIC_TEXT_PATHS:
        contents = (ROOT / relative_path).read_text(encoding="utf-8").lower()
        for phrase in retired:
            assert phrase not in contents, f"{phrase!r} returned in {relative_path}"


def test_every_packaged_locale_has_a_localised_scpn_tagline() -> None:
    """All shipped languages carry the same factual product identity."""

    locale_paths = sorted((ROOT / "src/fluctara/i18n/locales").glob("*.json"))
    assert len(locale_paths) == 20
    languages: set[str] = set()
    for path in locale_paths:
        locale = json.loads(path.read_text(encoding="utf-8"))
        language = locale["meta"]["language"]
        tagline = locale["common"]["tagline"]
        assert language not in languages
        languages.add(language)
        assert isinstance(tagline, str)
        assert "SCPN" in tagline
        assert len(tagline.strip()) >= 15
    assert languages == {
        "ar",
        "cs",
        "de",
        "en",
        "es",
        "fa",
        "fr",
        "he",
        "it",
        "ja",
        "ko",
        "nl",
        "pl",
        "pt",
        "ru",
        "sk",
        "uk",
        "ur",
        "zh-TW",
        "zh",
    }


def test_licence_and_citation_semantics_are_unchanged() -> None:
    """Identity copy cannot weaken licensing, authorship, or citation metadata."""

    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in licence
    assert "either version 3 of the License" in licence
    assert "(at your option) any later version" in licence
    assert "COMMERCIAL LICENSING" in licence
    assert "Copyright (C) 1998-2026 Miroslav Sotek / Anulum Institute" in licence

    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert "license: AGPL-3.0-or-later" in citation
    assert 'orcid: "https://orcid.org/0009-0009-3560-0851"' in citation
    assert "family-names: Šotek" in citation
    assert 'title: "Fluctara"' in citation


def test_technical_entrainment_contracts_remain_named() -> None:
    """Brand cleanup must not rename scientific or compatibility interfaces."""

    route = (ROOT / "src/fluctara/api/v1/entrainment.py").read_text(encoding="utf-8")
    crate = (ROOT / "fluctara-rs/crates/fluctara-entrainment/Cargo.toml").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert 'prefix="/api/v1/entrainment"' in route
    assert 'name = "fluctara-entrainment"' in crate
    assert "Most audio-entrainment tools" in readme
    assert "Evoked Vibrational State" in readme
    assert "entrainment depth" in readme
