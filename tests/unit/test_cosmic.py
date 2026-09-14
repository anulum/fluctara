# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic

from __future__ import annotations

from fluctara.cosmic.astrology import AstrologyCalculator
from fluctara.cosmic.geometry import CosmicGeometry


def test_get_body() -> None:
    geo = CosmicGeometry()
    body = geo.get_body("sirius")
    assert body is not None
    assert body.name == "Sirius"


def test_get_all_bodies() -> None:
    geo = CosmicGeometry()
    bodies = geo.get_all_bodies()
    assert len(bodies) > 0


def test_get_alignments() -> None:
    geo = CosmicGeometry()
    alignments = geo.get_alignments(0.0, orb=5.0)
    assert isinstance(alignments, list)


def test_frequency_mappings() -> None:
    geo = CosmicGeometry()
    fmap = geo.get_frequency_mappings()
    assert isinstance(fmap, dict)
    assert len(fmap) > 0


def test_pulsar_brainwave() -> None:
    geo = CosmicGeometry()
    freqs = geo.get_pulsar_brainwave_frequencies()
    assert isinstance(freqs, list)
    assert len(freqs) > 0


def test_astrology_calculate_chart() -> None:
    from datetime import datetime

    astro = AstrologyCalculator()
    chart = astro.calculate_chart(datetime(1990, 6, 15, 12, 0), 48.2, 16.37)
    assert len(chart.positions) > 0
    assert chart.ascendant is not None


def test_astrology_current_positions() -> None:
    astro = AstrologyCalculator()
    pos = astro.current_positions()
    assert "sun" in pos
    assert "moon" in pos


def test_astrology_chart_to_dict() -> None:
    from datetime import datetime

    astro = AstrologyCalculator()
    chart = astro.calculate_chart(datetime(2000, 1, 1, 0, 0), 0.0, 0.0)
    d = astro.chart_to_dict(chart)
    assert "aspects" in d or "positions" in d


def test_astrology_fixed_star_conjunctions() -> None:
    from datetime import datetime

    from fluctara.cosmic.astrology import all_positions

    astro = AstrologyCalculator()
    moment = datetime(2000, 1, 1)
    positions = all_positions(moment)
    conj = astro.fixed_star_conjunctions(positions, moment, orb=5.0)
    assert isinstance(conj, list)
