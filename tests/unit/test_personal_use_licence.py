# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal use licence tests
"""That the grant is exact, that it is not personal data, and that it is one text."""

from __future__ import annotations

from typing import cast

import pytest
from tools.public_topic_content import LICENCE as LICENCE_PAGE

from fluctara.licensing import personal_use
from fluctara.licensing.personal_use import (
    LICENCE_URL,
    LICENCE_VERSION,
    PERMITTED,
    PROHIBITED,
    CopyMark,
    LicenceError,
    licence_digest,
    short_notice,
)

# --- the version is bound to the text ----------------------------------------


def test_the_digest_moves_when_a_clause_moves(monkeypatch: pytest.MonkeyPatch) -> None:
    """A version naming terms nobody can reconstruct is a label, not a licence."""

    before = licence_digest()
    monkeypatch.setattr(
        personal_use,
        "PROHIBITED",
        (*PROHIBITED, "Playing it backwards."),
    )
    assert licence_digest() != before


def test_the_digest_is_stable_for_unchanged_terms() -> None:
    assert licence_digest() == licence_digest()
    assert len(licence_digest()) == 64


def test_the_short_notice_names_the_version_and_the_full_text() -> None:
    """It goes into a tag field, so it has to carry its own address."""

    notice = short_notice()
    assert LICENCE_VERSION in notice
    assert LICENCE_URL in notice
    assert "Personal use only" in notice


# --- a copy reference must not disclose the buyer -----------------------------


@pytest.mark.parametrize("reference", [None, ""])
def test_a_missing_copy_reference_is_refused(reference: object) -> None:
    """An absent value must not become an apparently anonymous copy mark."""

    with pytest.raises(LicenceError, match="non-empty string"):
        CopyMark(cast(str, reference))


@pytest.mark.parametrize(
    "reference",
    [
        "buyer@example.com",
        "Jan Novak",
        "FLX-ABCDEFGH.com",
        "jan.novak@fluctara.com",
    ],
)
def test_a_reference_that_would_publish_the_buyer_is_refused(reference: str) -> None:
    """Metadata travels with the file: an address there is a disclosure we caused."""

    with pytest.raises(LicenceError, match="opaque"):
        CopyMark(reference)


@pytest.mark.parametrize(
    "reference",
    ["FLX-order-17", "flx-7QK2M9AB", "FLX-SHORT", "7QK2M9AB", "FLX-7QK2M9AI"],
)
def test_a_reference_outside_the_shape_is_refused(reference: str) -> None:
    with pytest.raises(LicenceError):
        CopyMark(reference)


def test_an_opaque_reference_names_the_copy_without_naming_a_person() -> None:
    mark = CopyMark("FLX-7QK2M9AB")
    assert "FLX-7QK2M9AB" in mark.notice
    assert "individually identified" in mark.notice


# --- the page and the file say the same thing ---------------------------------


def _bullets(heading: str) -> tuple[str, ...]:
    for section in LICENCE_PAGE.sections:
        if section.heading == heading:
            return section.bullets
    raise AssertionError(f"the licence page has no section {heading!r}")


def test_the_published_page_states_exactly_the_permitted_clauses() -> None:
    """The site generator runs without the package installed, so the copy is
    authored twice. This is what keeps the two from drifting apart."""

    assert _bullets("What the licence permits") == PERMITTED


def test_the_published_page_states_exactly_the_prohibited_clauses() -> None:
    assert _bullets("What it does not permit") == PROHIBITED


def test_the_published_page_names_the_version_the_files_carry() -> None:
    body = " ".join(
        paragraph for section in LICENCE_PAGE.sections for paragraph in section.paragraphs
    )
    assert LICENCE_VERSION in body


def test_the_page_does_not_claim_the_file_enforces_the_licence() -> None:
    """Overstating this would be the one dishonest thing the page could do."""

    headings = {section.heading for section in LICENCE_PAGE.sections}
    assert "The file itself does not enforce this" in headings
