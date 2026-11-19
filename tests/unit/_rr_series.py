# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic RR-interval Series for Tests
"""Synthetic RR-interval series for the HRV coherence tests.

Underscore-prefixed so pytest does not collect it. A resonance-breathing pattern is a
slow sinusoid in the beat-to-beat intervals; ``rhythm`` builds one, sampled at each beat
as a heart-rate monitor would report it.
"""

from __future__ import annotations

import math


def rhythm(beats: int, hz: float = 0.1, amp: float = 50.0) -> list[float]:
    """RR intervals (ms) around 1000 ms carrying a sinusoid of ``hz`` and ``amp`` ms."""
    rr: list[float] = []
    elapsed = 0.0
    for _ in range(beats):
        value = 1000.0 + amp * math.sin(2.0 * math.pi * hz * elapsed)
        rr.append(value)
        elapsed += value / 1000.0
    return rr
