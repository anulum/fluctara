# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spaceweather
"""REST endpoints for space weather and consciousness correlation."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter

from fluctara.spaceweather.engine import SpaceWeatherEngine

router = APIRouter(prefix="/api/v1/spaceweather", tags=["spaceweather"])

_engine: SpaceWeatherEngine | None = None


def _lazy() -> SpaceWeatherEngine:
    global _engine
    if _engine is None:
        _engine = SpaceWeatherEngine()
    return _engine


@router.get("/current")
def get_current() -> Any:
    return asdict(_lazy().get_current())


@router.get("/recommendations")
def recommendations() -> Any:
    eng = _lazy()
    snap = eng.get_current()
    return eng._build_recommendations(snap.kp, snap.schumann, snap.solar_wind)
