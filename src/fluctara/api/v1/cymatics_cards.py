# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ed25519-signed Cymatic Resonance Card routes
"""Published public key set (anonymous GET) and authenticated signed Resonance Card minting."""

from __future__ import annotations

import base64
import logging
from typing import Final, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.cymatics.cards import (
    RESONANCE_CARD_SCHEMA_V1,
    PrivateDataLeakError,
    ResonanceCardKeySet,
    ResonanceCardParameterRefusal,
    ResonanceCardPayload,
    ResonanceCardRequest,
    ResonanceCardUnavailable,
    create_signed_resonance_card,
    load_resonance_card_keyring,
    public_card_key_set,
)
from fluctara.cymatics.images import Implementation

router = APIRouter()
logger = logging.getLogger(__name__)

CARD_SIGNING_UNAVAILABLE: Final = "Resonance card signing is currently unavailable."
"""Caller-safe 503 detail returned when signing keys are absent, invalid, or revoked."""

CARD_RENDER_REFUSED: Final = "The Resonance Card engine refused this request."
"""Caller-safe 422 detail for non-authored ``ValueError`` exceptions during card rendering."""


class ResonanceCardResponse(BaseModel):
    """Signed Resonance Card PNG with dual PNG-chunk and QR/short-code verification metadata."""

    schema_version: Literal["fluctara.resonance-card.v1"] = RESONANCE_CARD_SCHEMA_V1
    card_id: str
    key_id: str
    verification_token: str
    verification_url: str
    payload: ResonanceCardPayload
    implementation: Implementation
    image_format: Literal["png"] = "png"
    width: int
    height: int
    image_base64: str


@router.get("/cards/keys", response_model=ResonanceCardKeySet)
def resonance_card_keys() -> ResonanceCardKeySet:
    """Return the versioned Ed25519 public keys and revoked key IDs for client-side verification."""
    try:
        return public_card_key_set(load_resonance_card_keyring())
    except ResonanceCardUnavailable:
        raise HTTPException(503, CARD_SIGNING_UNAVAILABLE) from None


@router.post("/cards", response_model=ResonanceCardResponse)
def create_resonance_card(request: ResonanceCardRequest) -> ResonanceCardResponse:
    """Render and sign one non-PHI Cymatic Resonance Card PNG with PNG chunk and QR footer."""
    try:
        keyring = load_resonance_card_keyring()
        card = create_signed_resonance_card(request, keyring)
    except (PrivateDataLeakError, ResonanceCardParameterRefusal) as exc:
        raise HTTPException(422, str(exc)) from None
    except ResonanceCardUnavailable:
        raise HTTPException(503, CARD_SIGNING_UNAVAILABLE) from None
    except ValueError as exc:
        logger.warning("Resonance card render refused a request: %s", exc)
        raise HTTPException(422, CARD_RENDER_REFUSED) from None
    return ResonanceCardResponse(
        card_id=card.payload.id,
        key_id=card.key_id,
        verification_token=card.verification_token,
        verification_url=card.verification_url,
        payload=card.payload,
        implementation=card.implementation,
        width=card.width,
        height=card.height,
        image_base64=base64.b64encode(card.png).decode("ascii"),
    )
