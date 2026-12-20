# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Sections
"""Section constructors and the sections several entries share."""

from __future__ import annotations

from fluctara.learn.entries import Evidence, Section, Source
from fluctara.learn.sources import CARLSON_1985, CCW_COMPILATION, DEAN_KELLY_2003


def tradition(
    heading: str,
    text: str = "",
    items: tuple[str, ...] = (),
    sources: tuple[Source, ...] = (CCW_COMPILATION,),
) -> Section:
    """Return a section reporting what astrological or other cultural tradition holds."""
    return Section(heading, Evidence.CULTURAL_TRADITION, text, items, sources)


def esoteric(
    heading: str,
    text: str = "",
    items: tuple[str, ...] = (),
    sources: tuple[Source, ...] = (CCW_COMPILATION,),
) -> Section:
    """Return a section reporting modern esoteric teaching."""
    return Section(heading, Evidence.ESOTERIC_TRADITION, text, items, sources)


ASTROLOGY_TESTS = Section(
    "What controlled tests found",
    Evidence.ESTABLISHED_SCIENCE,
    "Controlled tests have not found that chart placements describe people. In a double-blind "
    "test, astrologers matched birth charts to personality profiles no better than chance, and "
    "more than two thousand people born within minutes of each other were no more alike than "
    "unrelated people. The meanings on this page are reported as tradition, for reflection "
    "and for FLUCTARA's openly exploratory research, not as descriptions of anyone.",
    sources=(CARLSON_1985, DEAN_KELLY_2003),
)
