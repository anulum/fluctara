# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Dose-Response Model
"""Tests for the cumulative-exposure dose-response model.

Covers the initial state, dose accumulation across sessions, the ceiling
(E_max) plateau, the decay of the current effect between sessions, the optimal
next-session prediction with its no-session and zero-decay paths, ``reset``, and
the effect computation in both the compiled-Rust and Python-only CI runtimes.

Relocated from the dissolved test_wave2_features.py bucket and converted into
the dedicated module contract.
"""

from __future__ import annotations

import time

from fluctara.intelligence.dose_response import DoseResponseModel


def test_session_responses_exposes_per_session_evs() -> None:
    model = DoseResponseModel()
    model.add_session(evs_score=80.0, duration_min=20.0)
    model.add_session(evs_score=62.0, duration_min=20.0)
    assert model.session_responses == [80.0, 62.0]
    assert DoseResponseModel().session_responses == []


def test_initial_state() -> None:
    state = DoseResponseModel().current_state()
    assert state.cumulative_dose == 0.0
    assert state.session_count == 0


def test_add_session_increases_dose() -> None:
    s = DoseResponseModel().add_session(evs_score=70, duration_min=30)
    assert s.cumulative_dose > 0
    assert s.session_count == 1
    assert s.peak_effect > 0


def test_multiple_sessions_accumulate() -> None:
    m = DoseResponseModel()
    m.add_session(60, 20)
    s = m.add_session(70, 30)
    assert s.session_count == 2
    assert s.cumulative_dose > 12.0  # 60*20/100 + 70*30/100


def test_optimal_next_session_after_a_session() -> None:
    m = DoseResponseModel()
    m.add_session(50, 20)
    assert m.optimal_next_session_hours() > 0


def test_optimal_next_session_without_history_is_zero() -> None:
    assert DoseResponseModel().optimal_next_session_hours() == 0.0


def test_zero_decay_rate_paths() -> None:
    # decay_rate=0 takes the guarded fallback in both the half-life estimate and
    # the optimal-interval prediction rather than dividing by zero.
    m = DoseResponseModel(decay_rate=0.0)
    m.add_session(70, 30)
    assert m.current_state().estimated_half_life_h == 999.0
    assert m.optimal_next_session_hours() == 24.0


def test_reset() -> None:
    m = DoseResponseModel()
    m.add_session(50, 20)
    m.reset()
    assert m.current_state().session_count == 0


def test_decay_reduces_current_effect() -> None:
    m = DoseResponseModel(decay_rate=100.0)  # very fast decay
    m.add_session(70, 30)
    time.sleep(0.01)
    state = m.current_state()
    assert state.current_effect <= state.peak_effect


def test_ceiling_effect_plateaus() -> None:
    m = DoseResponseModel(e_max=80.0, ed50=10.0)
    for _ in range(50):
        m.add_session(70, 30)
    assert m.current_state().peak_effect <= 80.0


def test_serialized_exposure_round_trips_through_the_public_model_contract() -> None:
    original = DoseResponseModel(e_max=72.0, ed50=240.0, decay_rate=0.03)
    original.add_session(68.0, 25.0)
    original.add_session(74.0, 30.0)

    restored = DoseResponseModel.from_dict(original.to_dict())

    assert restored.e_max == 72.0
    assert restored.ed50 == 240.0
    assert restored.decay_rate == 0.03
    assert restored.session_responses == [68.0, 74.0]
    assert restored.current_state().cumulative_dose == original.current_state().cumulative_dose


def test_empty_serialized_exposure_restores_the_documented_defaults() -> None:
    restored = DoseResponseModel.from_dict({})

    assert restored.e_max == 85.0
    assert restored.ed50 == 500.0
    assert restored.decay_rate == 0.015
    assert restored.session_responses == []
