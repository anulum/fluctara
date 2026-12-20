# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ed25519-signed Cymatic Resonance Cards (PNG chunks + re-encode-surviving QR)
"""Signed Cymatic Resonance Cards with dual PNG-chunk and re-encode-surviving QR verification.

Cards carry only non-PHI session provenance (programme title, evidence tier, duration,
mathematical wavefield kind, palette, issued timestamp, and an optional non-private summary).
Zero account identifiers, email addresses, HRV, EEG, or biometric fields may appear in the
signed payload, PNG chunks, or printed QR/short-code token.

Two verification paths share one canonical Ed25519 signature backed by a versioned key set
and explicit key revocation list:

1. **Raw PNG path:** canonical envelope stored in both ``tEXt`` and ``iTXt`` PNG chunks.
2. **Social-re-encode-surviving path:** an ISO/IEC 18004 ECC-M QR code printed in the card
   footer encoding ``<verify_base_url>#c=FLC1.<payload_b64url>.<sig_b64url>``. Because URL
   fragments are never sent to a server by browsers, visiting ``/verify/card`` reveals zero
   card contents to the server—only the public signing key set is fetched.
"""

from __future__ import annotations

import json
import re
import secrets
import struct
import zlib
from datetime import UTC, datetime
from typing import Literal

import numpy as np
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from numpy.typing import NDArray

from fluctara.cymatics.card_keys import CARD_KEY_ID_ENV as CARD_KEY_ID_ENV
from fluctara.cymatics.card_keys import CARD_REVOKED_KEYS_ENV as CARD_REVOKED_KEYS_ENV
from fluctara.cymatics.card_keys import CARD_SIGNING_KEY_ENV as CARD_SIGNING_KEY_ENV
from fluctara.cymatics.card_keys import CARD_VERIFY_KEYS_ENV as CARD_VERIFY_KEYS_ENV
from fluctara.cymatics.card_keys import (
    RESONANCE_CARD_KEYS_SCHEMA_V1 as RESONANCE_CARD_KEYS_SCHEMA_V1,
)
from fluctara.cymatics.card_keys import ResonanceCardKey as ResonanceCardKey
from fluctara.cymatics.card_keys import ResonanceCardKeyring as ResonanceCardKeyring
from fluctara.cymatics.card_keys import ResonanceCardKeySet as ResonanceCardKeySet
from fluctara.cymatics.card_keys import ResonanceCardUnavailable as ResonanceCardUnavailable
from fluctara.cymatics.card_keys import b64url_decode, b64url_encode
from fluctara.cymatics.card_keys import load_resonance_card_keyring as load_resonance_card_keyring
from fluctara.cymatics.card_keys import public_card_key_set as public_card_key_set
from fluctara.cymatics.card_models import MAX_CARD_NOTE_UTF8_BYTES as MAX_CARD_NOTE_UTF8_BYTES
from fluctara.cymatics.card_models import MAX_CARD_TITLE_UTF8_BYTES as MAX_CARD_TITLE_UTF8_BYTES
from fluctara.cymatics.card_models import RESONANCE_CARD_SCHEMA_V1 as RESONANCE_CARD_SCHEMA_V1
from fluctara.cymatics.card_models import CardVerificationResult as CardVerificationResult
from fluctara.cymatics.card_models import EvidenceTier as EvidenceTier
from fluctara.cymatics.card_models import (
    ResonanceCardParameterRefusal as ResonanceCardParameterRefusal,
)
from fluctara.cymatics.card_models import ResonanceCardPayload as ResonanceCardPayload
from fluctara.cymatics.card_models import ResonanceCardRequest as ResonanceCardRequest
from fluctara.cymatics.card_models import SignedResonanceCard as SignedResonanceCard
from fluctara.cymatics.card_models import encoded_card_field_bytes as encoded_card_field_bytes
from fluctara.cymatics.card_privacy import PrivateDataLeakError as PrivateDataLeakError
from fluctara.cymatics.card_privacy import assert_no_private_fields as assert_no_private_fields
from fluctara.cymatics.card_privacy import scan_private_fields as scan_private_fields
from fluctara.cymatics.card_render import (
    _paint_footer_metadata,
    _plan_footer_layout,
    _render_wavefield_rgb,
)
from fluctara.cymatics.images import _chunk
from fluctara.cymatics.qr import decode_qr_from_rgb_tile, render_qr_rgb
from fluctara.cymatics.ttf_raster import load_system_unicode_fonts

CARD_TOKEN_PREFIX = "FLC1"
"""Prefix identifying a compact signed Resonance Card verification token."""

CARD_TEXT_KEYWORD = b"Fluctara resonance-card"
"""PNG ``tEXt`` chunk keyword storing the ASCII canonical signed envelope."""

CARD_ITXT_KEYWORD = b"Fluctara resonance-card-utf8"
"""PNG ``iTXt`` chunk keyword storing the UTF-8 canonical signed envelope."""

DEFAULT_VERIFY_BASE_URL = "https://app.fluctara.com/verify/card"
"""Default static client-side verifier URL embedded in the card QR code."""

_CARD_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _canonical_payload_bytes(payload: ResonanceCardPayload) -> bytes:
    body = payload.model_dump(mode="json", exclude_none=True)
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def create_signed_resonance_card(
    request: ResonanceCardRequest,
    keyring: ResonanceCardKeyring,
    *,
    verify_base_url: str = DEFAULT_VERIFY_BASE_URL,
    issued_at: datetime | None = None,
    card_id: str | None = None,
) -> SignedResonanceCard:
    """Render and Ed25519-sign a Cymatic Resonance Card PNG with dual chunk + QR provenance.

    Parameters
    ----------
    request : ResonanceCardRequest
        Request carrying the caller's operation details.
    keyring : ResonanceCardKeyring
        Keys available for signing the document.
    verify_base_url : str
        Base URL used to construct the card verification link.
    issued_at : datetime | None
        Timestamp to include in the signed card.
    card_id : str | None
        Identifier to assign to the signed card.

    Returns
    -------
    SignedResonanceCard
        Signed card containing the resonance data and verification link.

    Raises
    ------
    ResonanceCardParameterRefusal
        A card parameter fails validation before signing.
    ResonanceCardUnavailable
        If no active signing key is configured or the active key ID is revoked.

    Notes
    -----
    ``PrivateDataLeakError`` — If ``programme_title`` or ``summary`` contains PII or
    biometric markers.
    """
    if keyring.private_key is None or keyring.key_id is None:
        raise ResonanceCardUnavailable("resonance card signing key is not configured")
    if keyring.key_id in keyring.revoked_key_ids:
        raise ResonanceCardUnavailable("active resonance card signing key is revoked")

    title = request.programme_title.strip()
    summary = request.summary.strip() if request.summary else None
    assert_no_private_fields({"programme_title": title, "summary": summary})

    cid = secrets.token_hex(8) if card_id is None else card_id
    if not _CARD_ID_RE.match(cid):
        raise ResonanceCardParameterRefusal("card_id must be 16 lowercase hexadecimal characters")
    moment = (datetime.now(UTC) if issued_at is None else issued_at.astimezone(UTC)).replace(
        microsecond=0
    )
    payload = ResonanceCardPayload(
        id=cid,
        kid=keyring.key_id,
        p=title,
        ev=request.evidence_tier,
        d=request.duration_seconds,
        k=request.study.kind,
        pal=request.colour_scheme,
        at=moment.isoformat().replace("+00:00", "Z"),
        note=summary or None,
    )
    assert_no_private_fields(payload.model_dump(mode="json", exclude_none=True))

    payload_bytes = _canonical_payload_bytes(payload)
    signature = keyring.private_key.sign(payload_bytes)
    payload_b64 = b64url_encode(payload_bytes)
    sig_b64 = b64url_encode(signature)
    token = f"{CARD_TOKEN_PREFIX}.{payload_b64}.{sig_b64}"
    verify_url = f"{verify_base_url.rstrip('#')}#c={token}"

    qr_tile = render_qr_rgb(verify_url, module_px=3, quiet_modules=4)
    if qr_tile.shape[1] > request.width - 280:
        qr_tile = render_qr_rgb(verify_url, module_px=2, quiet_modules=4)
    qr_h, qr_w, _ = qr_tile.shape
    qr_c0 = request.width - qr_w - 16
    if qr_c0 < 16:
        raise ResonanceCardParameterRefusal("card width is too small for QR verification tile")
    left_max_x = qr_c0 - 16
    usable_w = max(60, left_max_x - 20)
    footer_layout = _plan_footer_layout(
        usable_w=usable_w,
        payload=payload,
        token=token,
        fonts=load_system_unicode_fonts(),
    )
    footer_h = max(256, qr_h + 24, footer_layout.required_height)
    wave_h = request.height - footer_h
    if wave_h < 256:
        raise ResonanceCardParameterRefusal(
            "card height is too small for wavefield and QR verification footer"
        )

    wave_rgb, implementation = _render_wavefield_rgb(
        request.study, request.colour_scheme, request.width, wave_h
    )
    canvas = np.zeros((request.height, request.width, 3), dtype=np.uint8)
    canvas[:wave_h, :, :] = wave_rgb
    # Dark footer panel with subtle top divider line and bright QR tile on the right.
    canvas[wave_h:, :, :] = np.asarray((10, 18, 24), dtype=np.uint8)
    canvas[wave_h : wave_h + 2, :, :] = np.asarray((84, 220, 238), dtype=np.uint8)
    qr_r0 = wave_h + (footer_h - qr_h) // 2
    canvas[qr_r0 : qr_r0 + qr_h, qr_c0 : qr_c0 + qr_w, :] = qr_tile
    _paint_footer_metadata(
        canvas,
        wave_h=wave_h,
        footer_h=footer_h,
        left_max_x=left_max_x,
        payload=payload,
        layout=footer_layout,
    )

    envelope_json = json.dumps(
        {
            "schema_version": RESONANCE_CARD_SCHEMA_V1,
            "key_id": keyring.key_id,
            "payload_base64url": payload_b64,
            "signature_base64url": sig_b64,
            "verification_token": token,
            "basis": "mathematical_study",
            "qualified_visual_output": False,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")

    scanlines = np.concatenate(
        (
            np.zeros((request.height, 1), dtype=np.uint8),
            canvas.reshape(request.height, request.width * 3),
        ),
        axis=1,
    )
    png = _PNG_SIG + _chunk(
        b"IHDR", struct.pack("!IIBBBBB", request.width, request.height, 8, 2, 0, 0, 0)
    )
    png += _chunk(b"tEXt", CARD_TEXT_KEYWORD + b"\x00" + envelope_json)
    png += _chunk(b"iTXt", CARD_ITXT_KEYWORD + b"\x00\x00\x00\x00\x00" + envelope_json)
    png += _chunk(b"IDAT", zlib.compress(scanlines.tobytes())) + _chunk(b"IEND", b"")

    return SignedResonanceCard(
        png=png,
        payload=payload,
        verification_token=token,
        verification_url=verify_url,
        key_id=keyring.key_id,
        implementation=implementation,
        width=request.width,
        height=request.height,
    )


def _extract_token_string(token_or_url: str) -> str:
    text = token_or_url.strip()
    if "#c=" in text:
        text = text.split("#c=", 1)[1].strip()
    return text


def verify_card_token(
    token_or_url: str,
    key_set: ResonanceCardKeySet,
    *,
    path: Literal["png_chunk", "qr_image", "token"] = "token",
) -> CardVerificationResult:
    """Verify a compact ``FLC1.<payload>.<sig>`` token or verifier URL against ``key_set``."""
    token = _extract_token_string(token_or_url)
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != CARD_TOKEN_PREFIX:
        return CardVerificationResult(False, "malformed_token", None, None, path)
    payload_b64, sig_b64 = parts[1], parts[2]
    try:
        payload_bytes = b64url_decode(payload_b64)
        sig_bytes = b64url_decode(sig_b64, 64)
        raw_obj = json.loads(payload_bytes.decode("utf-8"))
        payload = ResonanceCardPayload.model_validate(raw_obj)
    except Exception:
        return CardVerificationResult(False, "malformed_payload", None, None, path)

    if scan_private_fields(raw_obj):
        return CardVerificationResult(False, "private_data_rejected", None, payload.kid, path)
    if payload.kid in set(key_set.revoked_key_ids):
        return CardVerificationResult(False, "key_revoked", None, payload.kid, path)

    pub_entry = next((k for k in key_set.keys if k.key_id == payload.kid), None)
    if pub_entry is None:
        return CardVerificationResult(False, "unknown_key", None, payload.kid, path)
    try:
        pub = Ed25519PublicKey.from_public_bytes(b64url_decode(pub_entry.public_key_base64url, 32))
        pub.verify(sig_bytes, payload_bytes)
    except ValueError, InvalidSignature:
        return CardVerificationResult(False, "invalid_signature", None, payload.kid, path)

    return CardVerificationResult(True, None, payload, payload.kid, path)


def _extract_png_chunks(png_bytes: bytes) -> list[tuple[bytes, bytes]]:
    if not png_bytes.startswith(_PNG_SIG):
        raise ValueError("not a PNG file")
    pos = len(_PNG_SIG)
    chunks: list[tuple[bytes, bytes]] = []
    seen_iend = False
    while pos < len(png_bytes):
        if pos + 12 > len(png_bytes):
            raise ValueError("truncated PNG chunk header")
        length = struct.unpack("!I", png_bytes[pos : pos + 4])[0]
        kind = png_bytes[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        crc_end = data_end + 4
        if crc_end > len(png_bytes):
            raise ValueError("truncated PNG chunk")
        data = png_bytes[data_start:data_end]
        stored_crc = struct.unpack("!I", png_bytes[data_end:crc_end])[0]
        if (zlib.crc32(kind + data) & 0xFFFFFFFF) != stored_crc:
            raise ValueError(f"CRC mismatch in PNG {kind!r} chunk")
        chunks.append((kind, data))
        pos = crc_end
        if kind == b"IEND":
            seen_iend = True
            break
    if not seen_iend:
        raise ValueError("PNG missing IEND terminator")
    return chunks


def verify_card_png(png_bytes: bytes, key_set: ResonanceCardKeySet) -> CardVerificationResult:
    """Verify Path 1: validate PNG chunk CRCs and Ed25519 signature in ``tEXt``/``iTXt``."""
    try:
        chunks = _extract_png_chunks(png_bytes)
    except ValueError:
        return CardVerificationResult(False, "corrupt_png", None, None, "png_chunk")

    text_env: bytes | None = None
    itxt_env: bytes | None = None
    for kind, data in chunks:
        if kind == b"tEXt" and data.startswith(CARD_TEXT_KEYWORD + b"\x00"):
            text_env = data[len(CARD_TEXT_KEYWORD) + 1 :]
        elif kind == b"iTXt" and data.startswith(CARD_ITXT_KEYWORD + b"\x00\x00\x00\x00\x00"):
            itxt_env = data[len(CARD_ITXT_KEYWORD) + 5 :]

    if text_env is None and itxt_env is None:
        return CardVerificationResult(False, "missing_card_metadata", None, None, "png_chunk")
    if text_env is not None and itxt_env is not None and text_env != itxt_env:
        return CardVerificationResult(False, "mismatched_metadata_chunks", None, None, "png_chunk")

    chosen = text_env if text_env is not None else itxt_env
    assert chosen is not None
    try:
        env_obj = json.loads(chosen.decode("utf-8"))
        token = str(env_obj["verification_token"])
        if env_obj.get("schema_version") != RESONANCE_CARD_SCHEMA_V1:
            return CardVerificationResult(False, "unsupported_schema", None, None, "png_chunk")
    except Exception:
        return CardVerificationResult(False, "malformed_metadata_chunk", None, None, "png_chunk")

    if scan_private_fields(env_obj):
        return CardVerificationResult(False, "private_data_rejected", None, None, "png_chunk")
    return verify_card_token(token, key_set, path="png_chunk")


def verify_card_rgb(rgb: NDArray[np.uint8], key_set: ResonanceCardKeySet) -> CardVerificationResult:
    """Verify Path 2: locate and decode the footer QR code from raw/JPEG-re-encoded RGB pixels."""
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.shape[0] < 64 or rgb.shape[1] < 64:
        return CardVerificationResult(False, "invalid_image", None, None, "qr_image")
    h, w, _ = rgb.shape
    # Search the footer region without assuming QR stays right of w//2 or below h//2.
    # The wavefield always occupies at least the top 256 rows (or h//3 on smaller crops),
    # and the dark slate footer + cyan divider cleanly separate wavefield from the QR tile.
    y_search = min(256, h // 3) if h >= 512 else h // 2
    x_search = w // 4
    roi = rgb[y_search:, x_search:, :]
    luma = (
        0.2126 * roi[..., 0].astype(np.float64)
        + 0.7152 * roi[..., 1].astype(np.float64)
        + 0.0722 * roi[..., 2].astype(np.float64)
    )
    # First isolate the rightmost contiguous bright column block using the bottom strip
    # (strictly inside the dark slate footer, avoiding left-column text and wavefield).
    bottom_h = min(roi.shape[0], max(96, h // 4))
    bottom_luma = luma[roi.shape[0] - bottom_h :, :]
    bright_cols_bottom = np.sum(bottom_luma > 215.0, axis=0) >= max(16, bottom_h // 5)
    idx_cols = np.flatnonzero(bright_cols_bottom)
    if idx_cols.size == 0:
        return CardVerificationResult(False, "qr_not_found", None, None, "qr_image")
    c_end = int(idx_cols[-1])
    c_start = c_end
    while c_start > 0 and bright_cols_bottom[c_start - 1]:
        c_start -= 1
    col_strip = luma[:, c_start : c_end + 1]
    bright_rows = np.sum(col_strip > 215.0, axis=1) >= max(24, (c_end - c_start + 1) // 5)
    idx_rows = np.flatnonzero(bright_rows)
    if idx_rows.size == 0:
        return CardVerificationResult(False, "qr_not_found", None, None, "qr_image")
    r_end = int(idx_rows[-1])
    r_start = r_end
    while r_start > 0 and bright_rows[r_start - 1]:
        r_start -= 1
    qr_tile = roi[r_start : r_end + 1, c_start : c_end + 1, :]
    try:
        decoded_url = decode_qr_from_rgb_tile(qr_tile)
    except ValueError:
        return CardVerificationResult(False, "qr_decode_failed", None, None, "qr_image")
    return verify_card_token(decoded_url, key_set, path="qr_image")
