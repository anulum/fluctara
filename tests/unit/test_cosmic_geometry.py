# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Geometry

from __future__ import annotations

from fluctara.cosmic.astrology import AstrologyEngine, all_positions
from fluctara.cosmic.geometry import CosmicGeometry


def test_astrology_engine_init():
    eng = AstrologyEngine()
    assert eng is not None


def test_all_positions():
    from datetime import datetime

    positions = all_positions(datetime(2024, 6, 15, 12, 0))
    assert len(positions) > 0


def test_cosmic_geometry_init():
    geo = CosmicGeometry()
    assert geo is not None


def test_get_all_bodies():
    geo = CosmicGeometry()
    bodies = geo.get_all_bodies()
    assert len(bodies) > 0
