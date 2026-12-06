# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop session with the compiled engines (no scoring stand-ins)
"""Drive a session with the real EVS scorer, biometrics analyzer and coordinator.

The unit tests stand in an EVS scorer that scores every window, which hid that the real
scorer returns nothing until it has a target frequency: production sessions never left
ADAPTING. These tests use the compiled engines and run in the compiled-runtime CI job.
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING, SupportsIndex

import pytest

if TYPE_CHECKING:
    from fluctara_engine import _EEGBandPowers

    from fluctara.sessions.models import SessionState
    from fluctara.sessions.orchestrator import SessionOrchestrator

try:
    import fluctara_engine  # noqa: F401

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust extension not built")

_RATE = 256


def _sine(hz: float, count: int, offset: int = 0) -> list[float]:
    """Return ``count`` samples of a unit sine at ``hz`` and the EEG sample rate."""
    return [math.sin(2 * math.pi * hz * (offset + i) / _RATE) for i in range(count)]


def _state(orchestrator: SessionOrchestrator) -> SessionState:
    """Read the session state afresh (the orchestrator changes it on every tick)."""
    return orchestrator.state


def test_every_goal_names_a_protocol_the_engine_has() -> None:
    """A goal mapped to a missing protocol starts from nothing (as SLEEP and MEDITATE did)."""
    from fluctara.entrainment.runner import list_protocols
    from fluctara.sessions.orchestrator import GOAL_PROTOCOL_MAP

    known = {str(protocol["id"]) for protocol in list_protocols()}
    assert set(GOAL_PROTOCOL_MAP.values()) <= known


def test_a_real_session_reaches_entraining_on_the_protocol_frequency() -> None:
    """The scorer is pointed at the protocol's first frequency and the session scores.

    Each RR interval reaches the biometrics analyzer once: before, the orchestrator and
    the coordinator both fed every packet during entrainment.
    """
    from fluctara.biometrics.processing import BiometricsAnalyzer
    from fluctara.closedloop.coordinator import ClosedLoopCoordinator
    from fluctara.evs.scorer import EVSScorer
    from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
    from fluctara.sessions.orchestrator import SessionOrchestrator

    evs = EVSScorer(sample_rate=_RATE)
    bio = BiometricsAnalyzer()
    coordinator = ClosedLoopCoordinator()
    orchestrator = SessionOrchestrator()
    orchestrator.configure(evs=evs, bio=bio, coordinator=coordinator)
    orchestrator.start(
        StartSessionRequest(
            goal=SessionGoal.FOCUS,
            baseline_duration_s=0.05,
            target_duration_s=999.0,
            cooldown_s=0.05,
        )
    )

    orchestrator.tick({"eeg_channels": [_sine(10.0, 4 * _RATE)]})
    time.sleep(0.06)
    orchestrator.tick({"eeg_channels": [_sine(10.0, 4 * _RATE, 4 * _RATE)]})
    assert _state(orchestrator) == SessionState.ADAPTING
    assert evs.target_hz == pytest.approx(6.0)  # deep_focus starts in theta at 6 Hz
    assert coordinator.status()["target_frequency"] == pytest.approx(6.0)

    offset = 8 * _RATE
    for _ in range(40):
        orchestrator.tick({"eeg_channels": [_sine(6.0, _RATE, offset)]})
        offset += _RATE
        if _state(orchestrator) == SessionState.ENTRAINING:
            break
    assert _state(orchestrator) == SessionState.ENTRAINING

    for rr in (812.0, 845.0, 801.0, 868.0, 822.0):
        orchestrator.tick({"eeg_channels": [_sine(6.0, _RATE, offset)], "hr_rr_ms": rr})
        offset += _RATE
    assert bio.hrv_buffer_len() == 5
    orchestrator.abort()


def test_live_sized_packets_yield_eeg_band_powers_with_the_real_analyzer() -> None:
    """A 10 Hz signal in 26-sample packets (an LSL poll) produces alpha-dominant bands.

    Bands used to need 256 samples in one packet, so live headsets always gave none.
    """
    from fluctara.biometrics.processing import BiometricsAnalyzer
    from fluctara.closedloop.coordinator import ClosedLoopCoordinator

    seen: list[_EEGBandPowers] = []

    class RecordingAnalyzer(BiometricsAnalyzer):
        """The compiled analyzer, recording the bands it computes."""

        def eeg_band_powers(
            self, signal: list[float], sample_rate: float | SupportsIndex | None = None
        ) -> _EEGBandPowers:
            bands = super().eeg_band_powers(signal, sample_rate)
            seen.append(bands)
            return bands

    bio = RecordingAnalyzer()
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(bio=bio)
    coordinator.start()
    signal = _sine(10.0, 26 * 12)
    for start in range(0, len(signal), 26):
        coordinator.evaluate_ingested({"eeg_channels": [signal[start : start + 26]]}, None)
    assert seen
    last = seen[-1]
    assert last["dominant"] == "Alpha"
    assert all(
        float(last["alpha"]) > float(last[band]) for band in ("delta", "theta", "beta", "gamma")
    )
