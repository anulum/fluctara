# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Live breathing session state
"""Session clocks and the measurements attached to a biometric decision."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BreathSession:
    """A paced-breathing session: its pattern, clocks, pause state, beat window and scores."""

    session_id: str
    pattern: dict[str, Any]
    start_monotonic: float
    started_at_epoch: float
    duration_seconds: float
    cycle_count: int = 0
    hrv_sample_count: int = 0
    rr_window: deque[float] = field(default_factory=deque)
    coherence_scores: list[float] = field(default_factory=list)
    is_active: bool = True
    is_paused: bool = False
    paused_at_monotonic: float | None = None
    paused_total_seconds: float = 0.0
    summary: dict[str, Any] | None = None
    choice_sequence: int | None = None

    def forget_readings(self, empty_level: str) -> bool:
        """Remove samples and their cached summary without stopping the pacer."""
        if not (self.rr_window or self.coherence_scores or self.hrv_sample_count):
            return False
        self.rr_window.clear()
        self.coherence_scores.clear()
        self.hrv_sample_count = 0
        if self.summary is not None:
            self.summary.update(
                coherence_average=0.0,
                coherence_max=0.0,
                coherence_level=empty_level,
                hrv_samples_collected=0,
            )
        return True
