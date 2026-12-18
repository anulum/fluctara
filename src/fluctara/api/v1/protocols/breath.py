# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath pacer routes
"""The breath pacer: start a session with a cited pattern, and list the patterns."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import Depends
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.protocols.routing import StrictNumber, family_router

router = family_router()

#: Accepted cited breathing pattern identifier literal for ``POST /breath/start``.
BreathPatternId = Literal[
    "coherence",
    "box",
    "relaxation_478",
    "physiological_sigh",
]


class BreathStartRequest(BaseModel):
    """Select a cited breathing pattern to start a breath-pacer session."""

    model_config = ConfigDict(extra="forbid", strict=True)
    pattern: BreathPatternId = "coherence"


class BreathHRVRequest(BaseModel):
    """Positive finite inter-beat interval in milliseconds."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    ibi_ms: StrictNumber = Field(..., gt=0.0)


@router.post("/breath/start", summary="Start a breath protocol")
def breath_start(
    req: BreathStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Begin a guided breathing protocol."""
    from dataclasses import asdict

    from fluctara.protocols.breath_pacer import BreathPacer

    bp = BreathPacer()
    session = bp.create_session(req.pattern, user_id=user_id)
    return asdict(session)


@router.get("/breath/patterns", summary="List breath patterns")
def breath_patterns() -> Any:
    """List the available breathing patterns."""
    from fluctara.protocols.breath_pacer import PATTERNS

    return {"patterns": PATTERNS}
