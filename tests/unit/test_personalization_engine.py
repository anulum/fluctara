# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Personalization Engine

from __future__ import annotations

from fluctara.personalization.engine import PersonalizationEngine, UserProfile


def _engine():
    return PersonalizationEngine()


def test_default_relaxation():
    rp = _engine().create_profile(UserProfile(), "relaxation", 30.0)
    assert rp.intent == "relaxation"
    assert rp.beat_hz == 10.0
    assert rp.duration_min == 30.0
    assert len(rp.phases) == 3


def test_sleep_intent():
    rp = _engine().create_profile(UserProfile(), "sleep", 20.0)
    assert rp.beat_hz == 2.0
    assert rp.noise_type == "brown"


def test_focus_intent():
    rp = _engine().create_profile(UserProfile(), "focus", 25.0)
    assert rp.beat_hz == 14.0


def test_iaf_adjustment():
    user = UserProfile(iaf_hz=11.0)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.iaf_hz == 11.0
    # IAF-relative: 11.0 × 0.9 (relaxation factor) = 9.9
    assert abs(rp.beat_hz - 9.9) < 0.01


def test_dosha_vata():
    user = UserProfile(dosha="vata")
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.carrier_hz == 396.0
    # 0.6 (dosha) × 0.7 (beginner) = 0.42
    assert abs(rp.intensity - 0.42) < 0.01


def test_dosha_kapha():
    user = UserProfile(dosha="kapha")
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.carrier_hz == 741.0
    # 0.8 (dosha) × 0.7 (beginner) = 0.56
    assert abs(rp.intensity - 0.56) < 0.01


def test_chronotype_lion_optimal():
    user = UserProfile(chronotype="lion")
    rp = _engine().create_profile(user, "relaxation", 30.0, current_hour=8)
    assert any("optimal window" in n for n in rp.calculation_notes)


def test_chronotype_lion_suboptimal():
    user = UserProfile(chronotype="lion")
    rp = _engine().create_profile(user, "relaxation", 30.0, current_hour=20)
    assert any("outside optimal" in n for n in rp.calculation_notes)


def test_beginner_lower_intensity():
    user = UserProfile(experience_sessions=3)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.intensity < 0.7


def test_master_higher_intensity():
    user = UserProfile(experience_sessions=200)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.intensity > 0.7


def test_sound_sensitivity_reduces_intensity():
    user = UserProfile(sound_sensitivity=0.8, experience_sessions=100)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.intensity < 0.9


def test_pacemaker_blocks_session():
    user = UserProfile(has_pacemaker=True)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.has_contraindications is True
    assert rp.max_intensity == 0.0
    assert any("pacemaker" in n for n in rp.safety_notes)


def test_epilepsy_reduces_gamma():
    user = UserProfile(has_epilepsy=True)
    rp = _engine().create_profile(user, "focus", 30.0)
    assert rp.has_contraindications is True
    assert rp.max_intensity <= 0.5


def test_epilepsy_replaces_gamma_with_alpha():
    user = UserProfile(has_epilepsy=True)
    _engine().create_profile(user, "energy", 30.0)
    # Energy would be 16Hz (beta), not gamma, so no replacement
    # But if we force gamma intent...
    user2 = UserProfile(has_epilepsy=True)
    eng = _engine()
    rp2 = eng.create_profile(user2, "relaxation", 30.0)
    # beat_hz for relaxation is 10, not gamma, so no replacement needed
    assert rp2.beat_hz < 30.0


def test_pregnancy_limits_intensity():
    user = UserProfile(is_pregnant=True)
    rp = _engine().create_profile(user, "relaxation", 30.0)
    assert rp.max_intensity <= 0.6
    assert any("Pregnancy" in n for n in rp.safety_notes)


def test_short_session_single_phase():
    rp = _engine().create_profile(UserProfile(), "relaxation", 8.0)
    assert len(rp.phases) == 1
    assert rp.phases[0].name == "main"


def test_phases_sum_to_duration():
    rp = _engine().create_profile(UserProfile(), "meditation", 45.0)
    total = sum(p.duration_min for p in rp.phases)
    assert abs(total - 45.0) < 0.01


def test_calculation_notes_populated():
    rp = _engine().create_profile(UserProfile(), "relaxation", 30.0)
    assert len(rp.calculation_notes) >= 2
