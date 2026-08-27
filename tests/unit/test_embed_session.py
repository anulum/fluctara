# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Regulation Session
"""Tests for the embeddable regulation session façade.

Covers the biometric ``observe`` path (calming, activating, and near-target
rationales; the first-reading adjustment and the update-interval throttle), the
rule-driven ``apply_protocol_shift`` path with its safe-band floor/ceiling
flags, dose-response ``guidance`` through both an injected advisor and the
default one, the bounded ``recent`` decision history, the properties, and
``reset``. The controller's minimum interval is set to zero where back-to-back
adjustments are needed; an injected controller is used to exercise the band
bounds deterministically.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

import numpy as np

from fluctara.closedloop.frequency_controller import FrequencyController
from fluctara.embed.contract import BiometricReading, RegulationDecision
from fluctara.embed.session import _MAX_DECISIONS, RegulationSession, _stream_coherence
from fluctara.intelligence.dose_response import DoseResponseModel
from fluctara.intelligence.dose_response_advisor import (
    Advisory,
    AdvisoryBasis,
    AdvisoryKind,
    AdvisorySeverity,
    DoseResponseAdvisor,
)


def _immediate_session(**kwargs: Any) -> RegulationSession:
    """A session whose controller adjusts on every reading (no throttle)."""
    controller = FrequencyController(
        base_beat_hz=kwargs.pop("base_beat_hz", 10.0),
        target_coherence=kwargs.pop("target_coherence", 0.6),
        min_interval_s=0.0,
    )
    return RegulationSession(controller=controller, **kwargs)


class _StubAdvisor:
    """Advisor double that records the model it was handed."""

    def __init__(self, advisories: list[Advisory]) -> None:
        self._advisories = advisories
        self.seen: object | None = None

    def advise(self, model: object) -> list[Advisory]:
        self.seen = model
        return self._advisories


class TestConstruction:
    def test_defaults(self) -> None:
        session = RegulationSession()
        assert session.beat_hz == 10.0
        assert session.target_coherence == 0.6
        assert session.recent() == ()

    def test_injected_controller_is_authoritative(self) -> None:
        controller = FrequencyController(base_beat_hz=7.5, target_coherence=0.4)
        session = RegulationSession(controller=controller, base_beat_hz=99.0)
        assert session.beat_hz == 7.5
        assert session.target_coherence == 0.4


class TestObserve:
    def test_first_reading_adjusts(self) -> None:
        session = _immediate_session()
        decision = session.observe(BiometricReading(coherence=0.3))
        assert isinstance(decision, RegulationDecision)
        assert decision.adjusted is True
        assert decision.coherence == 0.3

    def test_low_coherence_calms(self) -> None:
        session = _immediate_session()
        decision = session.observe(BiometricReading(coherence=0.1))
        assert decision.delta_hz < 0.0
        assert decision.target_beat_hz < 10.0
        assert "calming" in decision.rationale

    def test_high_coherence_activates(self) -> None:
        session = _immediate_session()
        decision = session.observe(BiometricReading(coherence=0.95))
        assert decision.delta_hz > 0.0
        assert decision.target_beat_hz > 10.0
        assert "activating" in decision.rationale

    def test_on_target_holds(self) -> None:
        session = _immediate_session(target_coherence=0.6)
        decision = session.observe(BiometricReading(coherence=0.6))
        assert decision.adjusted is True
        assert decision.delta_hz == 0.0
        assert "near target" in decision.rationale

    def test_interval_throttle_holds_beat(self) -> None:
        session = RegulationSession(base_beat_hz=10.0, min_interval_s=5.0)
        first = session.observe(BiometricReading(coherence=0.2))
        second = session.observe(BiometricReading(coherence=0.2))
        assert first.adjusted is True
        assert second.adjusted is False
        assert second.delta_hz == 0.0
        assert second.target_beat_hz == first.target_beat_hz
        assert "acknowledged within the update interval" in second.rationale


class TestProtocolShift:
    def test_in_band_shift(self) -> None:
        session = _immediate_session()
        decision = session.apply_protocol_shift(1.5)
        assert decision.coherence is None
        assert decision.adjusted is True
        assert decision.target_beat_hz == 11.5
        assert decision.at_floor is False
        assert decision.at_ceiling is False
        assert "protocol shift" in decision.rationale

    def test_shift_clamps_to_floor(self) -> None:
        session = _immediate_session()
        decision = session.apply_protocol_shift(-100.0)
        assert decision.target_beat_hz == FrequencyController.MIN_BEAT_HZ
        assert decision.at_floor is True
        assert decision.at_ceiling is False

    def test_shift_clamps_to_ceiling(self) -> None:
        session = _immediate_session()
        decision = session.apply_protocol_shift(100.0)
        assert decision.target_beat_hz == FrequencyController.MAX_BEAT_HZ
        assert decision.at_ceiling is True
        assert decision.at_floor is False


class TestGuidance:
    def test_delegates_to_injected_advisor(self) -> None:
        advisory = Advisory(
            kind=AdvisoryKind.POPULATION_PRIOR_PROJECTION,
            severity=AdvisorySeverity.INFO,
            basis=AdvisoryBasis.UNCALIBRATED_POPULATION_PRIOR,
            message="stub",
            evidence=(),
            claim_boundary="stub boundary",
        )
        stub = _StubAdvisor([advisory])
        session = RegulationSession(advisor=cast(DoseResponseAdvisor, stub))
        model = DoseResponseModel()
        result = session.guidance(model)
        assert result == [advisory]
        assert stub.seen is model

    def test_default_advisor_returns_list(self) -> None:
        session = RegulationSession()
        model = DoseResponseModel()
        model.add_session(evs_score=70.0, duration_min=30.0)
        result = session.guidance(model)
        assert isinstance(result, list)
        assert all(isinstance(item, Advisory) for item in result)


class TestHistory:
    def test_recent_orders_oldest_first(self) -> None:
        session = _immediate_session()
        session.observe(BiometricReading(coherence=0.2))
        session.observe(BiometricReading(coherence=0.8))
        recent = session.recent()
        assert len(recent) == 2
        assert recent[0].coherence == 0.2
        assert recent[1].coherence == 0.8

    def test_recent_limit(self) -> None:
        session = _immediate_session()
        for _ in range(5):
            session.observe(BiometricReading(coherence=0.5))
        assert len(session.recent(2)) == 2
        assert len(session.recent(50)) == 5

    def test_recent_non_positive_is_empty(self) -> None:
        session = _immediate_session()
        session.observe(BiometricReading(coherence=0.5))
        assert session.recent(0) == ()
        assert session.recent(-3) == ()

    def test_history_is_capped(self) -> None:
        session = _immediate_session()
        for _ in range(_MAX_DECISIONS + 5):
            session.observe(BiometricReading(coherence=0.5))
        assert len(session.recent(_MAX_DECISIONS + 100)) == _MAX_DECISIONS


class TestReset:
    def test_reset_restores_base_and_clears_history(self) -> None:
        session = _immediate_session()
        session.observe(BiometricReading(coherence=0.1))
        assert session.beat_hz != 10.0
        session.reset()
        assert session.beat_hz == 10.0
        assert session.recent() == ()


def _phase_locked(freq_hz: Any, sample_rate: Any, n: Any, amp: float = 30.0) -> Any:
    """Two identical sine channels — maximally phase-coherent."""
    t = np.arange(n) / sample_rate
    wave = amp * np.sin(2 * np.pi * freq_hz * t)
    return [wave.copy(), wave.copy()]


class TestObserveStream:
    def test_stream_coherence_in_unit_interval(self) -> None:
        channels = _phase_locked(10.0, 256.0, 512)
        c = _stream_coherence(channels, 256.0)
        assert 0.0 <= c <= 1.0

    def test_phase_locked_channels_are_highly_coherent(self) -> None:
        c = _stream_coherence(_phase_locked(10.0, 256.0, 512), 256.0)
        assert c > 0.8

    def test_noise_channels_are_less_coherent_than_locked(self) -> None:
        rng = np.random.default_rng(7)
        noise = [rng.standard_normal(512) * 30.0, rng.standard_normal(512) * 30.0]
        locked = _stream_coherence(_phase_locked(10.0, 256.0, 512), 256.0)
        assert _stream_coherence(cast("Sequence[Sequence[float]]", noise), 256.0) < locked

    def test_observe_stream_returns_decision(self) -> None:
        session = _immediate_session()
        decision = session.observe_stream(_phase_locked(10.0, 256.0, 512), 256.0)
        assert isinstance(decision, RegulationDecision)
        assert decision.adjusted is True
        assert decision.coherence is not None
        assert 0.0 <= decision.coherence <= 1.0
        assert session.recent()[-1] is decision

    def test_flatline_channels_use_uniform_fallback(self) -> None:
        # All-flat channels get ~zero quality weight; the degenerate-weight guard
        # falls back to uniform weighting rather than dividing by zero.
        flat = [np.full(512, 5.0), np.full(512, 5.0)]
        c = _stream_coherence(cast("Sequence[Sequence[float]]", flat), 256.0)
        assert 0.0 <= c <= 1.0
