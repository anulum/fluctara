# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic CGP
"""Unit tests for the base CGP calculation functions (calculate_cgp,
calculate_temporal_cgp, interpret_transits).

Relocated from the dissolved test_final_gaps.py bucket, which was the only test
exercising these base cosmic/cgp.py functions directly — the realtime wrapper and
the /api/v1/cgp routes call them indirectly, but a sysmon import-order artifact
(cgp is imported at app construction, before per-test tracing) leaves the bodies
unattributed there. The imports stay inside each test so the module loads within
the traced test body.
"""

from __future__ import annotations

from datetime import datetime


def test_cgp_score() -> None:
    from fluctara.cosmic.cgp import calculate_cgp

    score = calculate_cgp(datetime(2024, 6, 15, 12, 0))
    assert score.total is not None
    assert score.dominant_planet is not None
    assert score.dominant_element in ("fire", "water", "air", "earth")


def test_cgp_temporal() -> None:
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(datetime(2024, 6, 15), hours=6, step_hours=2)
    assert len(scores) == 3


def test_cgp_transits() -> None:
    from fluctara.cosmic.cgp import interpret_transits

    transits = interpret_transits(datetime(2024, 6, 15, 12, 0))
    assert isinstance(transits, list)
    if transits:
        assert transits[0].recommended_protocol is not None
