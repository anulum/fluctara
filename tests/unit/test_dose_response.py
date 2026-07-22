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
the Rust delegation contract for the effect computation (the pure-Python path
runs because ``fluctara_engine`` ships no ``py_dose_effect`` in this build).

Relocated from the dissolved test_wave2_features.py bucket (the only cover of
this module — there was no test_dose_response.py) and extended to the reachable
ceiling (the Rust-import success block stays uncovered without a compiled build).
"""

from __future__ import annotations

import time

import pytest

import fluctara.intelligence.dose_response as dr_mod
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


def test_current_state_delegates_to_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # With the Rust engine present the effect computation is delegated to
    # py_dose_effect; force _HAS_RUST and inject a stand-in that pins the mapping.
    monkeypatch.setattr(dr_mod, "_HAS_RUST", True)
    monkeypatch.setattr(
        dr_mod, "_rust_dose", lambda dose, emax, ed50, decay, hrs: (77.0, 55.0, 42.0), raising=False
    )
    m = DoseResponseModel()
    m.add_session(70, 30)
    state = m.current_state()
    assert state.peak_effect == 77.0
    assert state.current_effect == 55.0
    assert state.estimated_half_life_h == 42.0
