# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resonance Card schema, request and payload models, and result records
"""Resonance Card schema identifiers, request and signed payload models, and result records."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.cymatics.images import Implementation
from fluctara.cymatics.studies import ColourScheme, Study

RESONANCE_CARD_SCHEMA_V1: Literal["fluctara.resonance-card.v1"] = "fluctara.resonance-card.v1"
"""Canonical schema version for signed Cymatic Resonance Card envelopes."""

EvidenceTier = Literal["established", "preliminary", "exploratory", "artistic"]

#: Maximum canonical JSON-encoded UTF-8 byte length for card programme titles.
MAX_CARD_TITLE_UTF8_BYTES = 80

#: Maximum canonical JSON-encoded UTF-8 byte length for optional non-private card notes.
MAX_CARD_NOTE_UTF8_BYTES = 100


class ResonanceCardParameterRefusal(ValueError):
    """An authored, caller-safe refusal of a Resonance Card parameter value."""


def encoded_card_field_bytes(value: str) -> int:
    """Return exact UTF-8 byte length of ``value`` after compact JSON string encoding."""
    return len(json.dumps(value.strip(), ensure_ascii=False).encode("utf-8")) - 2


def _validate_utf8_budget(value: str | None, *, max_bytes: int, field_label: str) -> str | None:
    """Enforce one shared encoded UTF-8 byte ceiling so every accepted card fits QR Version 20 M."""
    if value is None:
        return None
    encoded_len = encoded_card_field_bytes(value)
    if encoded_len > max_bytes:
        raise ValueError(
            f"{field_label} exceeds the {max_bytes}-byte UTF-8 Resonance Card limit "
            f"({encoded_len} bytes)"
        )
    return value


class ResonanceCardPayload(BaseModel):
    """Canonical non-PHI metadata signed by Ed25519 for both PNG and QR verification."""

    model_config = ConfigDict(extra="forbid")

    v: Literal[1] = 1
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    kid: str = Field(pattern=r"^[A-Za-z0-9._-]{1,32}$")
    p: str = Field(min_length=1, max_length=64)
    ev: EvidenceTier
    d: int = Field(ge=1, le=86_400)
    k: Literal["chladni", "faraday", "lissajous", "oscilloscope", "spectrum", "scpn"]
    pal: ColourScheme
    at: str = Field(min_length=20, max_length=32)
    note: str | None = Field(default=None, max_length=80)

    @field_validator("p")
    @classmethod
    def _check_title_bytes(cls, value: str) -> str:
        checked = _validate_utf8_budget(
            value, max_bytes=MAX_CARD_TITLE_UTF8_BYTES, field_label="programme_title"
        )
        assert checked is not None
        return checked

    @field_validator("note")
    @classmethod
    def _check_note_bytes(cls, value: str | None) -> str | None:
        return _validate_utf8_budget(
            value, max_bytes=MAX_CARD_NOTE_UTF8_BYTES, field_label="summary"
        )


class ResonanceCardRequest(BaseModel):
    """Bounded authenticated request to render and sign a Cymatic Resonance Card."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["fluctara.resonance-card.v1"] = RESONANCE_CARD_SCHEMA_V1
    programme_title: str = Field(min_length=1, max_length=64)
    evidence_tier: EvidenceTier
    duration_seconds: int = Field(ge=1, le=86_400)
    study: Study
    colour_scheme: ColourScheme = ColourScheme.SCPN
    summary: str | None = Field(default=None, max_length=80)
    width: int = Field(default=768, ge=512, le=1024)
    height: int = Field(default=960, ge=640, le=1280)

    @field_validator("programme_title")
    @classmethod
    def _check_request_title_bytes(cls, value: str) -> str:
        checked = _validate_utf8_budget(
            value, max_bytes=MAX_CARD_TITLE_UTF8_BYTES, field_label="programme_title"
        )
        assert checked is not None
        return checked

    @field_validator("summary")
    @classmethod
    def _check_request_summary_bytes(cls, value: str | None) -> str | None:
        return _validate_utf8_budget(
            value, max_bytes=MAX_CARD_NOTE_UTF8_BYTES, field_label="summary"
        )


@dataclass(frozen=True, slots=True)
class SignedResonanceCard:
    """Rendered PNG card bytes alongside its dual-path signed verification artefacts."""

    png: bytes
    payload: ResonanceCardPayload
    verification_token: str
    verification_url: str
    key_id: str
    implementation: Implementation
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class CardVerificationResult:
    """Fail-closed verification outcome for a PNG card, RGB image, or QR/short token."""

    valid: bool
    reason: str | None
    payload: ResonanceCardPayload | None
    key_id: str | None
    path: Literal["png_chunk", "qr_image", "token"]
