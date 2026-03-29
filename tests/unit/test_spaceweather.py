# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Spaceweather

from __future__ import annotations

from fluctara.spaceweather.engine import SpaceWeatherEngine


def test_snapshot_fields():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    assert snap.kp.value >= 0
    assert snap.solar_wind.speed_km_s > 0
    assert snap.schumann.primary_hz > 7.0


def test_recommendations():
    eng = SpaceWeatherEngine()
    snap = eng.get_current()
    recs = eng._build_recommendations(snap.kp, snap.schumann, snap.solar_wind)
    assert "recommended_frequencies" in recs
    assert isinstance(recs["recommended_frequencies"], list)


def test_snapshot_caching():
    eng = SpaceWeatherEngine()
    s1 = eng.get_current()
    s2 = eng.get_current()
    assert s1.kp.value == s2.kp.value
