# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL Research Profiles & XML Auto-Mapping API Routes
"""Authenticated LSL research profile catalogue and ``<desc>`` XML auto-mapping routes.

Mounted under ``/api/v1/self-tracking-studies/lsl-profiles``. Processes stream
header metadata (labels, case-sensitive UCUM unit declarations, channel-type
physical dimension validation, and 3D electrode coordinates) without receiving
or persisting biometric readings. Device modules are imported lazily inside
handlers so importing this router never triggers hardware or scientific stacks.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.refusals import refusal_detail

#: Maximum accepted LSL ``<info>`` / ``<desc>`` XML payload size in UTF-8 bytes.
MAX_LSL_XML_BYTES = 131_072

router = APIRouter(prefix="/lsl-profiles")


class LslAutoMapRequest(BaseModel):
    """Request body carrying an LSL ``<info>`` or ``<desc>`` XML stream header."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    xml_desc: str = Field(..., min_length=1, max_length=MAX_LSL_XML_BYTES)
    stream_name: str = Field(default="", max_length=256)
    stream_type: str = Field(default="", max_length=64)
    nominal_srate_hz: float = Field(default=0.0, ge=0.0, le=100_000.0)


@router.get("")
def list_lsl_research_profiles(
    _user_id: Annotated[str, Depends(get_current_user_id)],
) -> dict[str, Any]:
    """Return all fifteen unqualified research LSL hardware ecosystem profiles."""
    from fluctara.devices.neuro.lsl_profiles import LSL_RESEARCH_PROFILES

    return {"profiles": [asdict(profile) for profile in LSL_RESEARCH_PROFILES]}


@router.post("/auto-map")
def auto_map_lsl_stream_xml(
    body: LslAutoMapRequest,
    _user_id: Annotated[str, Depends(get_current_user_id)],
) -> dict[str, Any]:
    """Validate an LSL ``<info>`` or ``<desc>`` XML header and return SI/UCUM mappings."""
    from fluctara.devices.neuro.lsl_profiles import parse_lsl_desc_xml

    try:
        mapped = parse_lsl_desc_xml(
            body.xml_desc,
            stream_name=body.stream_name,
            stream_type=body.stream_type,
            nominal_srate_hz=body.nominal_srate_hz,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Invalid LSL stream description")
        ) from exc
    return asdict(mapped)
