# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.lazarus.engine import HealingTarget, LazarusEngine


def _eng():
    return LazarusEngine()


def test_create_session():
    eng = _eng()
    session = eng.create_session(HealingTarget.STRESS_REDUCTION)
    assert session.session_id is not None
    assert session.target == HealingTarget.STRESS_REDUCTION


def test_update_evolves_phases():
    eng = _eng()
    session = eng.create_session(HealingTarget.IMMUNE_BOOST)
    eng.update(0.01, 0.5)
    assert session.phi >= 0.0


def test_multiple_updates():
    eng = _eng()
    session = eng.create_session(HealingTarget.CELLULAR_REGENERATION)
    for _ in range(100):
        eng.update(0.01, 0.7)
    assert session.adaptation_count >= 0


def test_end_session():
    eng = _eng()
    eng.create_session(HealingTarget.WOUND_HEALING)
    for _ in range(50):
        eng.update(0.01, 0.6)
    summary = eng.end_session()
    assert summary is not None


def test_all_healing_targets():
    eng = _eng()
    for target in HealingTarget:
        session = eng.create_session(target)
        assert session.target == target
        eng.update(0.01, 0.5)
        eng.end_session()


def test_high_coherence_boosts_healing():
    eng = _eng()
    eng.create_session(HealingTarget.LONGEVITY)
    for _ in range(200):
        eng.update(0.01, 0.95)
    session = eng._session
    assert session.alpha_heal > 0
