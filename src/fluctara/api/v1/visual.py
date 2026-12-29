# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Visual
"""REST endpoints for visual entrainment control."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from fluctara import __version__
from fluctara.first_use import made_once
from fluctara.visualization.vocabulary import (
    FIGURES,
    MODULATIONS,
    PROPOSED_FIGURES,
    SCHEMES,
    FigureCategory,
    RenderPath,
    SaleState,
    VocabularyError,
)

if TYPE_CHECKING:
    from fluctara.visualization.entrainment import VisualEntrainmentController


router = APIRouter(prefix="/api/v1/visual", tags=["visual"])
_controller: VisualEntrainmentController | None = None


@made_once
def _lazy() -> VisualEntrainmentController:
    global _controller
    if _controller is None:
        from fluctara.visualization.entrainment import VisualEntrainmentController

        _controller = VisualEntrainmentController()
    return _controller


VisualPatternName = Literal[
    "sine_pulse",
    "square_flash",
    "gamma_flicker",
    "color_cycle",
    "bilateral",
]


class ConfigureRequest(BaseModel):
    """Parameters for building an ITU-R BT.1702-3 gated visual configuration."""

    model_config = ConfigDict(allow_inf_nan=False)
    frequency_hz: float = Field(10.0, gt=0, le=1000.0)
    pattern: VisualPatternName = "sine_pulse"
    brightness: float = Field(0.7, ge=0.0, le=1.0)
    band: str | None = None
    has_epilepsy: bool = False


class SyncRequest(BaseModel):
    """Audio beat rate and target EEG band to synchronise visual modulation with."""

    model_config = ConfigDict(allow_inf_nan=False)
    audio_beat_hz: float = Field(10.0, gt=0, le=1000.0)
    band: str = "alpha"


class GalleryFigure(BaseModel):
    """One vocabulary figure with independently stated preview and sale authority."""

    id: str
    title: str
    category: FigureCategory
    implementation: str
    render_path: RenderPath
    sale_state: SaleState
    export_allowed: bool
    note: str


class GalleryScheme(BaseModel):
    """One colour definition, including schemes not directly selectable."""

    id: str
    title: str
    rgb: tuple[int, int, int] | None
    selectable: bool


class GalleryModulation(BaseModel):
    """One brightness curve and its publication state."""

    id: str
    title: str
    published: bool
    note: str


class GalleryProposal(BaseModel):
    """Requested view with no preview or execution authority."""

    id: str
    title: str
    category: FigureCategory
    unavailable_reason: str


class VisualGalleryCatalogue(BaseModel):
    """Versioned read-only projection of the server's visual vocabulary."""

    schema_version: Literal["fluctara.visual-gallery.v1"] = Field(alias="schema")
    implementation_version: str
    figures: list[GalleryFigure]
    schemes: list[GalleryScheme]
    modulations: list[GalleryModulation]
    proposed_figures: list[GalleryProposal]
    qualified_output_available: Literal[False]
    qualified_output_reason: str


@router.post("/configure")
def configure(req: ConfigureRequest) -> Any:
    """Compute a sub-3 Hz gated visual configuration for the requested parameters."""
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
    """Compute a sub-3 Hz gated visual configuration locked to an audio beat rate."""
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


@router.get("/catalogue", response_model=VisualGalleryCatalogue)
def gallery_catalogue() -> VisualGalleryCatalogue:
    """Discover real figure definitions without starting a visual stimulus.

    A still preview does not qualify a display, confer export rights or imply
    that the static study has been measured on the viewer's device.
    """
    return VisualGalleryCatalogue(
        schema="fluctara.visual-gallery.v1",
        implementation_version=__version__,
        figures=[
            GalleryFigure(
                id=item.name,
                title=item.title,
                category=item.category,
                implementation=item.implementation,
                render_path=item.render_path,
                sale_state=item.sale_state,
                export_allowed=item.sale_state is SaleState.DELIVERABLE,
                note=item.note,
            )
            for item in FIGURES
        ],
        schemes=[
            GalleryScheme(id=item.name, title=item.title, rgb=item.rgb, selectable=item.selectable)
            for item in SCHEMES
        ],
        modulations=[
            GalleryModulation(
                id=item.name, title=item.title, published=item.published, note=item.note
            )
            for item in MODULATIONS
        ],
        proposed_figures=[
            GalleryProposal(
                id=item.name,
                title=item.title,
                category=item.category,
                unavailable_reason=item.unavailable_reason,
            )
            for item in PROPOSED_FIGURES
        ],
        qualified_output_available=False,
        qualified_output_reason=(
            "No display-specific calibration, screening and measured output receipt is attached "
            "to this read-only gallery."
        ),
    )


@router.get("/previews/{figure_id}.svg", response_class=Response)
def gallery_preview(figure_id: str) -> Response:
    """Serve a deterministic motionless sample of a defined figure.

    An unknown identifier is refused; no parameter can start a flashing
    renderer or change a sale gate through this route.
    """
    from fluctara.visualization.gallery_preview import static_visual_preview

    try:
        svg = static_visual_preview(figure_id)
    except VocabularyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )
