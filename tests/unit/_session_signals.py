# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signals and phase transitions for session tests
"""Exercise the public session lifecycle with sampled signals and the real clock."""

from __future__ import annotations

import math
import time
from typing import Any

from fluctara.sessions.models import StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator

PHASE_S = 0.002
SAMPLES = 1280


def packet(hz: float = 10.0, count: int = SAMPLES) -> dict[str, Any]:
    """Generate a single EEG channel at 256 Hz with a peak amplitude of 20 µV."""
    return {"eeg_channels": [[20.0 * math.sin(math.tau * hz * i / 256) for i in range(count)]]}


def advance(session: SessionOrchestrator, data: dict[str, Any], state: str) -> dict[str, Any]:
    """Submit a packet and require the expected public state in the returned event."""
    event = session.tick(data)
    assert event is not None and event["state"] == state
    return event


def adapt(session: SessionOrchestrator, **options: Any) -> dict[str, Any]:
    """Measure a 10 Hz baseline and return the event selecting the protocol."""
    session.start(StartSessionRequest(baseline_duration_s=PHASE_S, **options))
    time.sleep(PHASE_S)
    return advance(session, packet(), "adapting")


def entrain(session: SessionOrchestrator, **options: Any) -> dict[str, Any]:
    """Start with a configured scorer and return the first scored event."""
    adapt(session, **options)
    event = advance(session, packet(), "entraining")
    assert event["evs_score"] == event["evs_snapshot"]["evs_score"]
    return event


def cool(session: SessionOrchestrator) -> dict[str, Any]:
    """Deliver the last scored packet of a short entrainment phase."""
    time.sleep(PHASE_S)
    return advance(session, packet(), "cooldown")


def complete(session: SessionOrchestrator) -> dict[str, Any]:
    """Allow a short cooldown to finish before submitting the final tick."""
    time.sleep(PHASE_S)
    return advance(session, {}, "complete")


def run(session: SessionOrchestrator, **options: Any) -> dict[str, Any]:
    """Take a configured session through all phases and return its final summary."""
    entrain(session, target_duration_s=PHASE_S, cooldown_s=PHASE_S, **options)
    cool(session)
    return complete(session)
