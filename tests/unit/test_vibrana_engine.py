# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.vibrana.engine import GeometryPattern, VIBRANAEngine, VIBRANAMode


def _eng():
    return VIBRANAEngine()


def test_init():
    eng = _eng()
    assert eng is not None


def test_configure():
    eng = _eng()
    eng.configure(VIBRANAMode.THEURGIC, GeometryPattern.THIRTEEN_FOLD)
    state = eng.state
    assert state.mode == VIBRANAMode.THEURGIC
    assert state.pattern == GeometryPattern.THIRTEEN_FOLD


def test_start_stop_session():
    eng = _eng()
    eng.start_session()
    state = eng.state
    assert state.is_active is True
    eng.stop_session()
    state = eng.state
    assert state.is_active is False


def test_sync_with_entrainment():
    eng = _eng()
    eng.start_session()
    eng.sync_with_entrainment(10.0, 0.8)
    state = eng.state
    assert state.sync_frequency > 0


def test_activate_petals():
    eng = _eng()
    eng.activate_petals([0, 1, 2, 3, 4])
    state = eng.state
    assert len(state.active_petals) == 5


def test_calculate_geometry_thirteen_fold():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.THIRTEEN_FOLD)
    assert geo is not None
    assert isinstance(geo, dict)


def test_calculate_geometry_flower():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.FLOWER_OF_LIFE)
    assert geo is not None


def test_calculate_geometry_torus():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.TORUS)
    assert geo is not None


def test_calculate_geometry_metatron():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.METATRON_CUBE)
    assert geo is not None


def test_calculate_geometry_merkaba():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.MERKABA)
    assert geo is not None


def test_calculate_geometry_sri_yantra():
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.SRI_YANTRA)
    assert geo is not None


def test_all_modes():
    eng = _eng()
    for mode in VIBRANAMode:
        eng.configure(mode)
        state = eng.state
        assert state.mode == mode
