# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Polyvagal Classifier
"""Tests for the polyvagal autonomic-state classifier (Porges 2011).

Covers the four classified states — ventral vagal, sympathetic, dorsal vagal
(freeze, gated on bradycardia) and the mixed fallback — the protocol each
recommends, and the bounded confidence across the HRV parameter grid.

Relocated from the dissolved test_wave2_features.py bucket (the only cover of
this module — there was no test_polyvagal.py).
"""

from __future__ import annotations

from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState


def _classifier() -> PolyvagalClassifier:
    return PolyvagalClassifier()


def test_ventral_vagal() -> None:
    result = _classifier().classify(rmssd_ms=50.0, hf_power=0.3, respiratory_rate=14.0)
    assert result.state == PolyvagalState.VENTRAL_VAGAL
    assert result.recommended_protocol == "focus"


def test_sympathetic() -> None:
    result = _classifier().classify(rmssd_ms=15.0, hf_power=0.05, respiratory_rate=20.0)
    assert result.state == PolyvagalState.SYMPATHETIC
    assert result.recommended_protocol == "coherence_breathing"


def test_dorsal_vagal_requires_bradycardia() -> None:
    result = _classifier().classify(
        rmssd_ms=8.0, hf_power=0.02, respiratory_rate=10.0, heart_rate_bpm=50.0
    )
    assert result.state == PolyvagalState.DORSAL_VAGAL
    assert result.recommended_protocol == "vagal_toning"


def test_mixed_state_fallback() -> None:
    # High RMSSD but insufficient HF power fits no dominant branch → mixed.
    result = _classifier().classify(rmssd_ms=28.0, hf_power=0.1, respiratory_rate=16.0)
    assert result.state == PolyvagalState.MIXED
    assert result.recommended_protocol == "balance"


def test_confidence_bounded_across_grid() -> None:
    c = _classifier()
    for rmssd in (5, 15, 30, 50, 80):
        for hf in (0.05, 0.2, 0.5):
            result = c.classify(rmssd_ms=float(rmssd), hf_power=hf, respiratory_rate=14.0)
            assert 0.0 <= result.confidence <= 1.0
