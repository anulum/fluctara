# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual
"""REST endpoints for visual entrainment control."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from fluctara.visualization.entrainment import VisualEntrainmentController


router = APIRouter(prefix="/api/v1/visual", tags=["visual"])
_controller: VisualEntrainmentController | None = None


def _lazy() -> VisualEntrainmentController:
    global _controller
    if _controller is None:
        from fluctara.visualization.entrainment import VisualEntrainmentController

        _controller = VisualEntrainmentController()
    return _controller


class ConfigureRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    frequency_hz: float = Field(10.0, gt=0)
    pattern: str = "sine_pulse"
    brightness: float = Field(0.7, ge=0.0, le=1.0)
    band: str | None = None
    has_epilepsy: bool = False


class SyncRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    audio_beat_hz: float = Field(10.0, gt=0)
    band: str = "alpha"


@router.post("/configure")
def configure(req: ConfigureRequest) -> Any:
    return (
        _lazy()
        .configure(
            req.frequency_hz,
            pattern=req.pattern,
            brightness=req.brightness,
            band=req.band,
            has_epilepsy=req.has_epilepsy,
        )
        .__dict__
    )


@router.post("/sync")
def sync(req: SyncRequest) -> Any:
    return _lazy().sync_params(req.audio_beat_hz, req.band).__dict__


@router.get("/patterns")
def list_patterns() -> Any:
    """Publish the curves and colour modes, read from the one place naming them.

    This list used to be written out here as well as in the vocabulary, so a
    curve added to one would silently not appear in the other.
    """

    from fluctara.visualization.entrainment import ColorMode
    from fluctara.visualization.vocabulary import published_modulations

    return {
        "patterns": [{"id": m.name, "name": m.title} for m in published_modulations()],
        "colour_modes": [{"id": mode.value, "name": mode.value.title()} for mode in ColorMode],
    }
