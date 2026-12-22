# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frequency references of the cosmic catalogue
"""The references that quote the Schumann modes agree with the table that holds them."""

from __future__ import annotations

from fluctara.cosmic.frequencies import frequency_map, reference
from fluctara.protocols.schumann import SCHUMANN_MODES


def test_the_schumann_references_quote_the_published_modes() -> None:
    """The three references exist and carry the value and spread of their mode."""
    keys = [key for key in frequency_map() if key.startswith("schumann")]
    assert keys == ["schumann", "schumann_mode_2", "schumann_mode_3"]
    for key, mode in zip(keys, SCHUMANN_MODES, strict=False):
        entry = reference(key.upper())
        assert entry is not None
        assert entry.frequency_hz == mode.frequency_hz
        low, high = mode.published_range_hz
        assert f"between {low} and {high} Hz" in entry.basis
