# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Extended tests for SpaceWeatherEngine and alert system."""

from __future__ import annotations

from fluctara.spaceweather.engine import SpaceWeatherEngine


def test_get_current():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert snap is not None
    assert snap.kp is not None
    assert snap.solar_wind is not None
    assert snap.schumann is not None


def test_cache_returns_same():
    eng = SpaceWeatherEngine()
    s1 = eng.get_current()
    s2 = eng.get_current()
    assert s1 is s2  # cached


def test_kp_range():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert 0 <= snap.kp.value <= 9


def test_solar_wind_positive():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert snap.solar_wind.speed_km_s > 0
    assert snap.solar_wind.density_cm3 > 0


def test_schumann_near_783():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert 7.0 <= snap.schumann.primary_hz <= 8.5


def test_classify_activity_quiet():
    eng = SpaceWeatherEngine()
    assert eng._classify_activity(1.0) == "quiet"


def test_classify_activity_storm():
    eng = SpaceWeatherEngine()
    assert eng._classify_activity(5.5) == "storm"


def test_classify_activity_severe():
    eng = SpaceWeatherEngine()
    assert eng._classify_activity(7.5) == "severe_storm"


def test_classify_activity_active():
    eng = SpaceWeatherEngine()
    assert eng._classify_activity(4.0) == "active"


def test_classify_activity_unsettled():
    eng = SpaceWeatherEngine()
    assert eng._classify_activity(3.0) == "unsettled"


def test_cosmic_ray_flux():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert 0 < snap.cosmic_ray_flux <= 1.0


def test_recommendations_dict():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert isinstance(snap.recommendations, dict)


def test_geomagnetic_activity_string():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert snap.geomagnetic_activity in {"quiet", "unsettled", "active", "storm", "severe_storm"}
