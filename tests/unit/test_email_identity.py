# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical email identity tests
"""Tests for the one shared email-normalisation rule."""

from __future__ import annotations

import pytest

from fluctara.platform.email_identity import normalise_email


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bob@example.com", "bob@example.com"),
        ("Bob@Example.com", "bob@example.com"),
        ("BOB@EXAMPLE.COM", "bob@example.com"),
        ("  bob@example.com  ", "bob@example.com"),
        ("\tBob@Example.com\n", "bob@example.com"),
    ],
)
def test_case_and_whitespace_fold_to_one_identity(raw: str, expected: str) -> None:
    assert normalise_email(raw) == expected


def test_casefold_collapses_non_ascii_case() -> None:
    """Case folding collapses ß to ss, which str.lower would not."""
    assert normalise_email("straße@x.com") == normalise_email("STRASSE@x.com")


def test_idempotent() -> None:
    once = normalise_email("  Bob@Example.com ")
    assert normalise_email(once) == once


def test_the_verification_store_uses_the_same_rule() -> None:
    """The token store's private alias resolves to this canonical function."""
    from fluctara.platform.email_verification_store import _normalise_email

    assert _normalise_email is normalise_email
