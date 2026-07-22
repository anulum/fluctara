# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sacred Geometry Visualizer

from __future__ import annotations

from typing import Any

from fluctara.sacredgeometry.visualizer import (
    GeometryPattern,
    SacredGeometryMode,
    SacredGeometryVisualizer,
)


def _eng() -> Any:
    return SacredGeometryVisualizer()


def test_init() -> None:
    eng = _eng()
    assert eng is not None


def test_configure() -> None:
    eng = _eng()
    eng.configure(SacredGeometryMode.THEURGIC, GeometryPattern.THIRTEEN_FOLD)
    state = eng.state
    assert state.mode == SacredGeometryMode.THEURGIC
    assert state.pattern == GeometryPattern.THIRTEEN_FOLD


def test_start_stop_session() -> None:
    eng = _eng()
    eng.start_session()
    state = eng.state
    assert state.is_active is True
    eng.stop_session()
    state = eng.state
    assert state.is_active is False


def test_sync_with_entrainment() -> None:
    eng = _eng()
    eng.start_session()
    eng.sync_with_entrainment(10.0, 0.8)
    state = eng.state
    assert state.sync_frequency > 0


def test_activate_petals() -> None:
    eng = _eng()
    eng.activate_petals([0, 1, 2, 3, 4])
    state = eng.state
    assert len(state.active_petals) == 5


def test_calculate_geometry_thirteen_fold() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.THIRTEEN_FOLD)
    assert geo is not None
    assert isinstance(geo, dict)


def test_calculate_geometry_flower() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.FLOWER_OF_LIFE)
    assert geo is not None


def test_calculate_geometry_torus() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.TORUS)
    assert geo is not None


def test_calculate_geometry_metatron() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.METATRON_CUBE)
    assert geo is not None


def test_calculate_geometry_merkaba() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.MERKABA)
    assert geo is not None


def test_calculate_geometry_sri_yantra() -> None:
    eng = _eng()
    geo = eng.calculate_geometry(GeometryPattern.SRI_YANTRA)
    assert geo is not None


def test_all_modes() -> None:
    eng = _eng()
    for mode in SacredGeometryMode:
        eng.configure(mode)
        state = eng.state
        assert state.mode == mode
