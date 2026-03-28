# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
