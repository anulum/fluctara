# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Project Identity Tests
"""Keep public brand descriptions factual without erasing technical vocabulary."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any, cast

import fluctara

ROOT = Path(__file__).parents[2]
SHORT_IDENTITY = "Rust-first SCPN audio engine with biometric feedback and Python"
# sha256 of the verbatim GNU Affero General Public License v3, LF line endings.
AGPL3_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"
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
    Path("src/fluctara/cli/__init__.py"),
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

    # The copyright statement must agree with the SPDX header every source file
    # carries. An earlier revision asserted "1998-2026 Miroslav Sotek", which
    # contradicted those headers on both the year and the spelling of the name.
    assert "© Concepts 1996–2026 Miroslav Šotek. All rights reserved." in licence
    assert "© Code 2020–2026 Miroslav Šotek. All rights reserved." in licence
    assert "Miroslav Sotek" not in licence

    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert "license: AGPL-3.0-or-later" in citation
    assert 'orcid: "https://orcid.org/0009-0009-3560-0851"' in citation
    assert "family-names: Šotek" in citation
    assert 'title: "Fluctara"' in citation


def test_licence_text_is_delivered_not_merely_referenced() -> None:
    """The repository ships the licence itself, byte for byte.

    The AGPL requires that a copy accompany the program, and both `README.md`
    and `CONTRIBUTING.md` link `LICENSE` as that copy. An earlier revision of
    `LICENSE` carried the line "[Full AGPL-3.0 text at ...]" in place of the
    licence, so the repository referenced a licence it did not deliver. This
    pins the delivery rather than the reference.
    """

    verbatim = (ROOT / "LICENSES" / "AGPL-3.0-or-later.txt").read_bytes()
    assert hashlib.sha256(verbatim).hexdigest() == AGPL3_SHA256

    licence = (ROOT / "LICENSE").read_bytes()
    # The root LICENSE opens with the same verbatim document and then states how
    # it applies to this work, so the licence text is a prefix of it.
    assert licence.startswith(verbatim)

    text = licence.decode("utf-8")
    assert "Full AGPL-3.0 text at" not in text
    assert "https://www.gnu.org/licenses/agpl-3.0.txt]" not in text

    # Section 13 is what makes this the Affero licence rather than the GPL.
    assert "13. Remote Network Interaction" in text

    # Every SPDX identifier the tree declares needs a matching licence file, or
    # a recipient cannot obtain the licence named in the header they read.
    declared = {path.stem for path in (ROOT / "LICENSES").iterdir() if path.is_file()}
    assert declared == {
        "AGPL-3.0-or-later",
        "BSD-3-Clause",
        "CC-BY-4.0",
        "CC-BY-SA-4.0",
        "LicenseRef-Owner-Supplied-Emblem",
        "MIT",
        "OFL-1.1",
        "PSF-2.0",
    }


def test_sqlalchemy_is_required_and_ort_stays_on_the_rc15_pin() -> None:
    """SQLAlchemy is imported on the request path, and ort has no 2.0 stable release."""
    project = pyproject_project()
    dependencies = cast(list[str], project["dependencies"])
    extras = cast(dict[str, list[str]], project["optional-dependencies"])
    assert any(item.startswith("sqlalchemy>") for item in dependencies)
    assert all(not item.startswith("sqlalchemy") for item in extras["all"])

    cargo = (ROOT / "fluctara-rs" / "Cargo.toml").read_text(encoding="utf-8")
    assert 'ort = "2.0.0-rc.15"' in cargo
    assert "No 2.0 stable release exists" not in cargo
    # fluctara-onnx is inside the wasm provenance closure. The rationale sits on
    # the same workspace pin in fluctara-llm, which that closure does not cover.
    llm = (ROOT / "fluctara-rs/crates/fluctara-llm/Cargo.toml").read_text(encoding="utf-8")
    assert "ort = { workspace = true }" in llm
    assert "No 2.0 stable release exists" in llm


def pyproject_project() -> dict[str, Any]:
    """Return the ``[project]`` table."""
    document = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return cast(dict[str, Any], document["project"])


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
    assert "Entrainment Verification Score" in readme
    assert "Evoked Vibrational State" not in readme
    assert "entrainment depth" in readme
