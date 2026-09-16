# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — What an astrological answer is
"""The one sentence every astrological answer carries.

The routes separate two things that look alike in the same response: a position computed from
astronomy, and a meaning that comes from a cultural tradition. The sentence says which is
which, so a reader is never left to guess, and it lives here once instead of being retyped in
each router.
"""

from __future__ import annotations

#: Carried by every route that returns an astrological reading.
TRADITION_DISCLAIMER = (
    "Experimental. Positions are astronomy; signs, houses, aspects, dignities and their "
    "meanings are cultural tradition, not evidence-based science. Do not use for clinical "
    "decisions."
)
