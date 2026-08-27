# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recorded self-tracking result contract tests
"""Require timezone-aware retained timestamps on every public result value."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from fluctara.contracts.self_tracking_results import PeriodObservation


def test_retained_result_timestamp_requires_a_utc_offset() -> None:
    with pytest.raises(ValidationError, match="UTC offset"):
        PeriodObservation(
            protocol_sha256="a" * 64,
            adherence=1.0,
            outcome_value=4.0,
            period_index=0,
            recorded_at=datetime(2026, 8, 27),
        )
