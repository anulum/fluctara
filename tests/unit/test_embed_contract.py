# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Regulation Contract
"""Tests for the embeddable regulation SDK data contract.

Covers :class:`BiometricReading` coherence-range validation (in-band values,
boundary values, and the out-of-range ``ValueError`` on both ends), its optional
timestamp, and the immutability of both frozen value types plus the ``None``
coherence a rule-driven :class:`RegulationDecision` carries.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from fluctara.embed.contract import BiometricReading, RegulationDecision


class TestBiometricReading:
    def test_stores_coherence(self) -> None:
        reading = BiometricReading(coherence=0.42)
        assert reading.coherence == 0.42
        assert reading.timestamp is None

    def test_stores_timestamp(self) -> None:
        reading = BiometricReading(coherence=0.5, timestamp=123.0)
        assert reading.timestamp == 123.0

    @pytest.mark.parametrize("coherence", [0.0, 1.0, 0.6])
    def test_accepts_in_band(self, coherence: Any) -> None:
        assert BiometricReading(coherence=coherence).coherence == coherence

    @pytest.mark.parametrize("coherence", [-0.01, 1.01, -5.0, 2.0])
    def test_rejects_out_of_band(self, coherence: Any) -> None:
        with pytest.raises(ValueError, match="coherence must be in"):
            BiometricReading(coherence=coherence)

    def test_is_frozen(self) -> None:
        reading = BiometricReading(coherence=0.3)
        with pytest.raises(dataclasses.FrozenInstanceError):
            field = "coherence"
            setattr(reading, field, 0.9)


class TestRegulationDecision:
    def test_stores_fields(self) -> None:
        decision = RegulationDecision(
            target_beat_hz=9.25,
            delta_hz=-0.75,
            coherence=0.1,
            adjusted=True,
            at_floor=False,
            at_ceiling=False,
            rationale="calming",
        )
        assert decision.target_beat_hz == 9.25
        assert decision.delta_hz == -0.75
        assert decision.coherence == 0.1
        assert decision.adjusted is True
        assert decision.rationale == "calming"

    def test_allows_none_coherence(self) -> None:
        decision = RegulationDecision(
            target_beat_hz=0.5,
            delta_hz=-9.5,
            coherence=None,
            adjusted=True,
            at_floor=True,
            at_ceiling=False,
            rationale="protocol shift",
        )
        assert decision.coherence is None
        assert decision.at_floor is True

    def test_is_frozen(self) -> None:
        decision = RegulationDecision(
            target_beat_hz=10.0,
            delta_hz=0.0,
            coherence=0.6,
            adjusted=False,
            at_floor=False,
            at_ceiling=False,
            rationale="held",
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            field = "target_beat_hz"
            setattr(decision, field, 11.0)
