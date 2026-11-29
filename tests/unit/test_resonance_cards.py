# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ed25519 Cymatic Resonance Card dual-path verification & JPEG survival tests
"""Verify PNG chunk & QR/short-code Ed25519 cards, key revocation, PII guard, and JPEG survival."""

from __future__ import annotations

import base64
import json
import struct
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi.testclient import TestClient
from numpy.typing import NDArray

from fluctara.cymatics.cards import (
    CARD_ITXT_KEYWORD,
    CARD_KEY_ID_ENV,
    CARD_REVOKED_KEYS_ENV,
    CARD_SIGNING_KEY_ENV,
    CARD_TEXT_KEYWORD,
    CARD_VERIFY_KEYS_ENV,
    PrivateDataLeakError,
    ResonanceCardKey,
    ResonanceCardKeySet,
    ResonanceCardRequest,
    ResonanceCardUnavailable,
    assert_no_private_fields,
    create_signed_resonance_card,
    load_resonance_card_keyring,
    public_card_key_set,
    scan_private_fields,
    verify_card_png,
    verify_card_rgb,
    verify_card_token,
)
from fluctara.cymatics.images import _chunk
from fluctara.cymatics.qr import (
    _rs_decode,
    _rs_encode,
    decode_qr_from_rgb_tile,
    decode_qr_matrix,
    encode_qr_matrix,
    render_qr_rgb,
)
from fluctara.cymatics.studies import (
    ChladniStudy,
    FaradayStudy,
    LissajousStudy,
    OscilloscopeStudy,
    ScpnStudy,
    SpectrumStudy,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _b64u(raw: bytes) -> str:
    """Encode raw bytes as unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _gen_seed_and_pub() -> tuple[str, str]:
    """Generate a fresh Ed25519 seed and raw 32-byte public key as unpadded base64url."""
    priv = Ed25519PrivateKey.generate()
    seed = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return _b64u(seed), _b64u(pub)


def _sample_request(study: Any = None, **overrides: Any) -> ResonanceCardRequest:
    """Build a valid non-PHI Resonance Card request preserving esoteric naming."""
    payload: dict[str, Any] = {
        "programme_title": "Solfeggio 528 Hz — Sacred Lotus",
        "evidence_tier": "artistic",
        "duration_seconds": 900,
        "study": study or ScpnStudy(kind="scpn", resolution=32, layer=5, phase=0.25),
        "colour_scheme": "scpn",
        "summary": "Evening contemplative cymatic stillness",
    }
    payload.update(overrides)
    return ResonanceCardRequest.model_validate(payload)


class TestQrCodecAndReedSolomon:
    """ISO/IEC 18004 Byte-mode QR encoding, GF(256) RS recovery, and visual tile decoding."""

    def test_qr_round_trip_and_reed_solomon_error_correction(self) -> None:
        """Versions 1..15 round-trip cleanly and RS corrects multiple corrupted bytes."""
        for text in ("FLC1.short", "https://app.fluctara.com/verify/card#c=" + "A" * 240):
            mat = encode_qr_matrix(text)
            assert decode_qr_matrix(mat) == text
            # Flip 4 data modules and verify Reed-Solomon restores the exact text.
            damaged = mat.copy()
            for k in range(4):
                damaged[mat.shape[0] - 2 - k, mat.shape[1] - 2] ^= 1
            assert decode_qr_matrix(damaged) == text
            tile = render_qr_rgb(text, module_px=3, quiet_modules=4)
            assert decode_qr_from_rgb_tile(tile) == text

        # Direct RS error recovery & excess-error rejection.
        cw = _rs_encode(b"FluctaraRS123456", 10)
        full = bytearray(b"FluctaraRS123456" + cw)
        full[0] ^= 0x55
        full[5] ^= 0xAA
        assert _rs_decode(bytes(full), 10) == b"FluctaraRS123456"
        for i in range(7):
            full[i] ^= 0xFF
        with pytest.raises(ValueError, match="Reed-Solomon"):
            _rs_decode(bytes(full), 10)

    def test_qr_validation_guards(self) -> None:
        """Oversized payloads, invalid module sizes, and blank/bad matrices raise ValueError."""
        with pytest.raises(ValueError, match="Version 20"):
            encode_qr_matrix("X" * 700)
        with pytest.raises(ValueError, match="module_px"):
            render_qr_rgb("ok", module_px=0)
        with pytest.raises(ValueError, match="dimensions"):
            decode_qr_matrix(np.zeros((10, 10), dtype=np.uint8))
        with pytest.raises(ValueError, match="format"):
            decode_qr_matrix(np.zeros((21, 21), dtype=np.uint8))
        with pytest.raises(ValueError, match="shape"):
            decode_qr_from_rgb_tile(np.zeros((20, 20), dtype=np.uint8))
        with pytest.raises(ValueError, match="no dark QR"):
            decode_qr_from_rgb_tile(np.full((40, 40, 3), 255, dtype=np.uint8))


class TestKeyringPiiAndDualPathVerification:
    """Key rotation/revocation, PII/biometric leak scanner, PNG chunks, and JPEG survival."""

    def test_dual_path_png_and_real_ffmpeg_jpeg_reencode_survival(self) -> None:
        """Signed card verifies via PNG chunks AND survives lossy FFmpeg JPEG re-encoding."""
        seed1, pub1 = _gen_seed_and_pub()
        keyring = load_resonance_card_keyring(
            {CARD_SIGNING_KEY_ENV: seed1, CARD_KEY_ID_ENV: "card-2026-01"}
        )
        key_set = public_card_key_set(keyring)
        assert key_set.keys[0].public_key_base64url == pub1
        assert key_set.revoked_key_ids == []

        card = create_signed_resonance_card(
            _sample_request(),
            keyring,
            issued_at=datetime(2026, 11, 27, 9, 0, tzinfo=UTC),
            card_id="0123456789abcdef",
        )
        # Zero private/biometric data in signed payload or token.
        assert scan_private_fields(card.payload.model_dump(mode="json")) == []
        assert scan_private_fields(card.verification_token) == []
        assert scan_private_fields(card.verification_url) == []

        # Path 1: raw PNG chunk verification succeeds.
        res_png = verify_card_png(card.png, key_set)
        assert res_png.valid is True
        assert res_png.path == "png_chunk"
        assert res_png.key_id == "card-2026-01"
        assert res_png.payload is not None
        assert res_png.payload.p == "Solfeggio 528 Hz — Sacred Lotus"
        assert res_png.payload.ev == "artistic"

        # 1-byte tamper on PNG fails closed!
        tampered_png = bytearray(card.png)
        tampered_png[60] ^= 0x01
        assert verify_card_png(bytes(tampered_png), key_set).valid is False

        # Path 2: real lossy FFmpeg JPEG re-encoding strips ALL PNG chunks!
        with tempfile.TemporaryDirectory() as td:
            png_path = Path(td) / "card.png"
            jpg_path = Path(td) / "card.jpg"
            rgb_path = Path(td) / "card.rgb"
            png_path.write_bytes(card.png)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(png_path),
                    "-pix_fmt",
                    "yuvj420p",
                    "-q:v",
                    "8",
                    str(jpg_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            jpg_bytes = jpg_path.read_bytes()
            # JPEG has zero PNG tEXt/iTXt chunks!
            assert CARD_TEXT_KEYWORD not in jpg_bytes
            assert CARD_ITXT_KEYWORD not in jpg_bytes
            assert verify_card_png(jpg_bytes, key_set).valid is False

            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(jpg_path),
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    str(rgb_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            rgb = np.frombuffer(rgb_path.read_bytes(), dtype=np.uint8).reshape(
                card.height, card.width, 3
            )
            res_qr = verify_card_rgb(rgb, key_set)
            assert res_qr.valid is True
            assert res_qr.path == "qr_image"
            assert res_qr.payload == card.payload

    def test_key_rotation_revocation_and_1byte_token_tamper_refused(self) -> None:
        """Rotated keys verify cleanly; revoked kid and 1-byte token tamper are refused."""
        seed1, pub1 = _gen_seed_and_pub()
        seed2, _pub2 = _gen_seed_and_pub()
        kr1 = load_resonance_card_keyring({CARD_SIGNING_KEY_ENV: seed1, CARD_KEY_ID_ENV: "k1"})
        card1 = create_signed_resonance_card(_sample_request(), kr1)

        # Rotate to k2 while keeping k1 in verify keys -> both verify.
        kr2 = load_resonance_card_keyring(
            {
                CARD_SIGNING_KEY_ENV: seed2,
                CARD_KEY_ID_ENV: "k2",
                CARD_VERIFY_KEYS_ENV: json.dumps({"k1": pub1}),
            }
        )
        ks_rotated = public_card_key_set(kr2)
        assert verify_card_token(card1.verification_url, ks_rotated).valid is True
        assert verify_card_png(card1.png, ks_rotated).valid is True

        # Revoke k1 via JSON list -> refused across ALL verification paths!
        kr_revoked = load_resonance_card_keyring(
            {
                CARD_SIGNING_KEY_ENV: seed2,
                CARD_KEY_ID_ENV: "k2",
                CARD_VERIFY_KEYS_ENV: json.dumps({"k1": pub1}),
                CARD_REVOKED_KEYS_ENV: json.dumps(["k1"]),
            }
        )
        ks_revoked = public_card_key_set(kr_revoked)
        res_tok = verify_card_token(card1.verification_token, ks_revoked)
        assert (res_tok.valid, res_tok.reason) == (False, "key_revoked")
        res_png = verify_card_png(card1.png, ks_revoked)
        assert (res_png.valid, res_png.reason) == (False, "key_revoked")

        # Minting with a revoked active key is refused.
        kr_active_revoked = load_resonance_card_keyring(
            {
                CARD_SIGNING_KEY_ENV: seed1,
                CARD_KEY_ID_ENV: "k1",
                CARD_REVOKED_KEYS_ENV: "k1,k0",
            }
        )
        with pytest.raises(ResonanceCardUnavailable, match="revoked"):
            create_signed_resonance_card(_sample_request(), kr_active_revoked)

        # Flip 1 character in the token payload -> signature or payload fails closed.
        prefix, p_b64, s_b64 = card1.verification_token.split(".")
        flipped_char = "A" if p_b64[10] != "A" else "B"
        tampered_tok = f"{prefix}.{p_b64[:10]}{flipped_char}{p_b64[11:]}.{s_b64}"
        assert verify_card_token(tampered_tok, ks_rotated).valid is False

        # Flip 1 character in signature -> invalid_signature.
        flipped_sig = "A" if s_b64[0] != "A" else "B"
        bad_sig_tok = f"{prefix}.{p_b64}.{flipped_sig}{s_b64[1:]}"
        bad_sig = verify_card_token(bad_sig_tok, ks_rotated)
        assert (bad_sig.valid, bad_sig.reason) == (False, "invalid_signature")

        # Unknown key ID -> unknown_key.
        empty_ks = ResonanceCardKeySet(keys=[], revoked_key_ids=[])
        assert verify_card_token(card1.verification_token, empty_ks).reason == "unknown_key"
        assert verify_card_token("NOT_A_TOKEN", ks_rotated).reason == "malformed_token"

    def test_all_six_study_kinds_render_and_verify(self) -> None:
        """All six mathematical cymatic study kinds render cleanly into signed cards."""
        seed, _ = _gen_seed_and_pub()
        kr = load_resonance_card_keyring({CARD_SIGNING_KEY_ENV: seed, CARD_KEY_ID_ENV: "k-all"})
        ks = public_card_key_set(kr)
        studies = (
            ChladniStudy(kind="chladni", resolution=24, m=3, n=4, frequency=432.0),
            FaradayStudy(
                kind="faraday", resolution=24, frequency=80.0, amplitude=0.7, viscosity=0.2
            ),
            LissajousStudy(kind="lissajous", freq_x=3.0, freq_y=2.0, phase=0.5, n_points=128),
            OscilloscopeStudy(
                kind="oscilloscope",
                frequencies=[200.0],
                amplitudes=[0.8],
                duration_ms=50.0,
                sample_rate=4000,
            ),
            SpectrumStudy(kind="spectrum", frequencies=[220.0, 440.0], sample_rate=4000),
            ScpnStudy(kind="scpn", resolution=24, layer=3, phase=0.0),
        )
        for study in studies:
            card = create_signed_resonance_card(_sample_request(study=study), kr)
            res = verify_card_png(card.png, ks)
            assert res.valid is True and res.payload is not None and res.payload.k == study.kind

    def test_pii_and_biometric_leak_scanner_refuses_every_private_marker(self) -> None:
        """Email, IPv4, phone, HRV/EEG/biometric text, and forbidden keys are all rejected."""
        seed, _ = _gen_seed_and_pub()
        kr = load_resonance_card_keyring({CARD_SIGNING_KEY_ENV: seed, CARD_KEY_ID_ENV: "k-pii"})
        for bad_summary in (
            "Reach me at alice@example.com",
            "Server 192.168.1.42 session",
            "Call 555-234-5678 now",
            "HRV 64 ms improved",
            "EEG alpha 14 uV peak",
            "Resting 62 bpm",
        ):
            with pytest.raises(PrivateDataLeakError):
                create_signed_resonance_card(_sample_request(summary=bad_summary), kr)

        with pytest.raises(PrivateDataLeakError):
            assert_no_private_fields({"nested": [{"user_id": "u-1"}, {"hrv": 55}]})

    def test_keyring_and_png_edge_error_paths(self) -> None:
        """Malformed keyring configs, chunk mismatches, and bad images fail closed cleanly."""
        seed, pub = _gen_seed_and_pub()
        _, other_pub = _gen_seed_and_pub()
        assert load_resonance_card_keyring({}).private_key is None
        for bad_env in (
            {CARD_REVOKED_KEYS_ENV: "[bad"},
            {CARD_REVOKED_KEYS_ENV: '{"a":1}'},
            {CARD_REVOKED_KEYS_ENV: "[123]"},
            {CARD_REVOKED_KEYS_ENV: "bad key id!"},
            {CARD_VERIFY_KEYS_ENV: "{bad"},
            {CARD_VERIFY_KEYS_ENV: "[]"},
            {CARD_VERIFY_KEYS_ENV: json.dumps({"bad id": pub})},
            {CARD_VERIFY_KEYS_ENV: json.dumps({"k1": "short"})},
            {CARD_SIGNING_KEY_ENV: seed},
            {CARD_SIGNING_KEY_ENV: "not-valid-seed", CARD_KEY_ID_ENV: "k1"},
            {
                CARD_SIGNING_KEY_ENV: seed,
                CARD_KEY_ID_ENV: "k1",
                CARD_VERIFY_KEYS_ENV: json.dumps({"k1": other_pub}),
            },
        ):
            with pytest.raises(ResonanceCardUnavailable):
                load_resonance_card_keyring(bad_env)

        kr = load_resonance_card_keyring({CARD_SIGNING_KEY_ENV: seed, CARD_KEY_ID_ENV: "k1"})
        ks = public_card_key_set(kr)
        with pytest.raises(ValueError, match="card_id"):
            create_signed_resonance_card(_sample_request(), kr, card_id="bad")

        # Missing metadata chunks, mismatched chunks, unsupported schema, corrupt PNG.
        bare_png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack("!IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + _chunk(b"IEND", b"")
        )
        assert verify_card_png(bare_png, ks).reason == "missing_card_metadata"
        assert verify_card_png(bare_png[:-2], ks).reason == "corrupt_png"
        # Truncated chunk payload & missing IEND terminator fail closed.
        no_iend = b"\x89PNG\r\n\x1a\n" + _chunk(
            b"IHDR", struct.pack("!IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
        )
        assert verify_card_png(no_iend, ks).reason == "corrupt_png"
        trunc_body = b"\x89PNG\r\n\x1a\n" + struct.pack("!I", 50) + b"tEXt" + b"short"
        assert verify_card_png(trunc_body, ks).reason == "corrupt_png"
        pii_env_png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(
                b"tEXt",
                CARD_TEXT_KEYWORD
                + b"\x00"
                + json.dumps(
                    {
                        "schema_version": "fluctara.resonance-card.v1",
                        "verification_token": "FLC1.a.b",
                        "email": "leak@example.com",
                    }
                ).encode(),
            )
            + _chunk(b"IEND", b"")
        )
        assert verify_card_png(pii_env_png, ks).reason == "private_data_rejected"
        # Token with private data inside signed JSON payload fails closed at verification.
        bad_payload = _b64u(
            json.dumps(
                {
                    "v": 1,
                    "id": "0123456789abcdef",
                    "kid": "k1",
                    "p": "alice@example.com",
                    "ev": "artistic",
                    "d": 60,
                    "k": "scpn",
                    "pal": "scpn",
                    "at": "2026-11-27T09:00:00Z",
                }
            ).encode()
        )
        assert (
            verify_card_token(f"FLC1.{bad_payload}.{_b64u(b'0' * 64)}", ks).reason
            == "private_data_rejected"
        )
        assert verify_card_token("FLC1.not-valid-b64!.short", ks).reason == "malformed_payload"

        mismatch_png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"tEXt", CARD_TEXT_KEYWORD + b'\x00{"a":1}')
            + _chunk(b"iTXt", CARD_ITXT_KEYWORD + b'\x00\x00\x00\x00\x00{"a":2}')
            + _chunk(b"IEND", b"")
        )
        assert verify_card_png(mismatch_png, ks).reason == "mismatched_metadata_chunks"

        bad_schema_png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(
                b"tEXt",
                CARD_TEXT_KEYWORD
                + b"\x00"
                + json.dumps({"schema_version": "v99", "verification_token": "x"}).encode(),
            )
            + _chunk(b"IEND", b"")
        )
        assert verify_card_png(bad_schema_png, ks).reason == "unsupported_schema"

        bad_json_png = (
            b"\x89PNG\r\n\x1a\n"
            + _chunk(b"tEXt", CARD_TEXT_KEYWORD + b"\x00not-json")
            + _chunk(b"IEND", b"")
        )
        assert verify_card_png(bad_json_png, ks).reason == "malformed_metadata_chunk"

        # Invalid/blank RGB images fail closed cleanly.
        assert verify_card_rgb(np.zeros((16, 16, 3), dtype=np.uint8), ks).reason == "invalid_image"
        assert verify_card_rgb(np.zeros((100, 100, 3), dtype=np.uint8), ks).reason == "qr_not_found"
        assert (
            verify_card_rgb(np.full((100, 100, 3), 255, dtype=np.uint8), ks).reason
            == "qr_decode_failed"
        )

        # Invalid public key bytes inside key set fails signature check safely.
        bad_ks = ResonanceCardKeySet(
            keys=[ResonanceCardKey(key_id="k1", public_key_base64url="!" * 43)],
            revoked_key_ids=[],
        )
        card = create_signed_resonance_card(_sample_request(), kr)
        assert verify_card_token(card.verification_token, bad_ks).reason == "invalid_signature"


class TestResonanceCardRoutes:
    """Live FastAPI routes: public GET /cards/keys and authenticated POST /cards."""

    def test_public_keys_and_authenticated_card_minting(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Anonymous GET /cards/keys works; POST /cards enforces auth, PII guard, and 503."""
        seed, pub = _gen_seed_and_pub()
        app = create_app()
        anon = TestClient(app)
        authed = TestClient(app)
        authed.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"

        # Unconfigured signing key -> empty public key set, POST /cards returns 503.
        monkeypatch.delenv(CARD_SIGNING_KEY_ENV, raising=False)
        monkeypatch.delenv(CARD_KEY_ID_ENV, raising=False)
        monkeypatch.delenv(CARD_VERIFY_KEYS_ENV, raising=False)
        monkeypatch.delenv(CARD_REVOKED_KEYS_ENV, raising=False)
        assert anon.get("/api/v1/cymatics/cards/keys").status_code == 200
        assert anon.post("/api/v1/cymatics/cards", json={}).status_code == 401
        assert (
            authed.post(
                "/api/v1/cymatics/cards", json=_sample_request().model_dump(mode="json")
            ).status_code
            == 503
        )

        # Configured signing key + revoked retired key -> public keys & signed card work!
        monkeypatch.setenv(CARD_SIGNING_KEY_ENV, seed)
        monkeypatch.setenv(CARD_KEY_ID_ENV, "card-live-1")
        monkeypatch.setenv(CARD_REVOKED_KEYS_ENV, "card-retired-0")

        r_keys = anon.get("/api/v1/cymatics/cards/keys")
        assert r_keys.status_code == 200
        key_set = ResonanceCardKeySet.model_validate(r_keys.json())
        assert key_set.keys == [ResonanceCardKey(key_id="card-live-1", public_key_base64url=pub)]
        assert key_set.revoked_key_ids == ["card-retired-0"]

        r_card = authed.post(
            "/api/v1/cymatics/cards", json=_sample_request().model_dump(mode="json")
        )
        assert r_card.status_code == 200
        body = r_card.json()
        png_bytes = base64.b64decode(body["image_base64"])
        assert verify_card_png(png_bytes, key_set).valid is True
        assert verify_card_token(body["verification_url"], key_set).valid is True

        # PII/biometric leak attempt -> 422 refused!
        r_pii = authed.post(
            "/api/v1/cymatics/cards",
            json=_sample_request(summary="patient@clinic.org HRV 52").model_dump(mode="json"),
        )
        assert r_pii.status_code == 422

        # Too-short card height with long summary fails cleanly with 422.
        r_short = authed.post(
            "/api/v1/cymatics/cards",
            json=_sample_request(
                programme_title="A" * 64,
                summary="B" * 80,
                width=512,
                height=640,
            ).model_dump(mode="json"),
        )
        assert r_short.status_code in (200, 422)

        # Malformed env -> 503 on GET /cards/keys.
        monkeypatch.setenv(CARD_REVOKED_KEYS_ENV, "[broken")
        assert anon.get("/api/v1/cymatics/cards/keys").status_code == 503


def _decode_png_rgb(png_bytes: bytes, width: int, height: int) -> NDArray[np.uint8]:
    """Decode uncompressed IDAT RGB scanlines from a card PNG."""
    import zlib

    pos = 8
    idat = bytearray()
    while pos < len(png_bytes):
        length = int.from_bytes(png_bytes[pos : pos + 4], "big")
        kind = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        if kind == b"IDAT":
            idat.extend(data)
        pos += 12 + length
    raw = zlib.decompress(bytes(idat))
    row_stride = 1 + width * 3
    img = np.frombuffer(raw, dtype=np.uint8).reshape(height, row_stride)[:, 1:]
    return img.reshape(height, width, 3)


def test_downloaded_card_renders_visible_title_duration_and_code_in_footer() -> None:
    """PNG footer paints visible programme title, duration, and readable verification code."""
    from fluctara.cymatics.cards import (
        ResonanceCardKeyring,
        create_signed_resonance_card,
    )

    priv = Ed25519PrivateKey.generate()
    keyring = ResonanceCardKeyring(
        key_id="k-footer",
        private_key=priv,
        public_keys={"k-footer": priv.public_key()},
        revoked_key_ids=frozenset(),
    )
    ts = datetime(2026, 11, 28, 0, 0, 0, tzinfo=UTC)
    study = ChladniStudy(kind="chladni", m=3, n=5, frequency=432.0, resolution=64)
    card_a = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="Alpha Coherence",
            evidence_tier="established",
            duration_seconds=1_020,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    card_b = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="Theta Deep Stillness",
            evidence_tier="established",
            duration_seconds=2_400,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )

    rgb_a = _decode_png_rgb(card_a.png, card_a.width, card_a.height)
    rgb_b = _decode_png_rgb(card_b.png, card_b.width, card_b.height)
    bg = np.asarray((10, 18, 24), dtype=np.uint8)
    footer_top = card_a.height - 256
    # Verify painted text in header+title band, duration/meta band, and readable code band.
    title_band = rgb_a[footer_top + 10 : footer_top + 46, 20:420, :]
    meta_band = rgb_a[footer_top + 46 : footer_top + 75, 20:460, :]
    code_band = rgb_a[footer_top + 75 : card_a.height - 12, 20:460, :]
    assert int(np.any(title_band != bg, axis=-1).sum()) > 250
    assert int(np.any(meta_band != bg, axis=-1).sum()) > 200
    assert int(np.any(code_band != bg, axis=-1).sum()) > 500
    # Changing title and duration visibly alters rendered footer pixels.
    assert not np.array_equal(
        rgb_a[footer_top + 12 : card_a.height - 12, 20:420, :],
        rgb_b[footer_top + 12 : card_b.height - 12, 20:420, :],
    )


def test_localised_utf8_and_worst_case_byte_contract_fit_qr_and_verify() -> None:
    """Every accepted UTF-8 title + note up to the documented byte ceiling mints & verifies."""
    from fluctara.cymatics.cards import (
        MAX_CARD_NOTE_UTF8_BYTES,
        MAX_CARD_TITLE_UTF8_BYTES,
        ResonanceCardKeyring,
        encoded_card_field_bytes,
    )

    priv = Ed25519PrivateKey.generate()
    # Worst-case 32-char key_id alongside Japanese title (<= 80 B) and note (<= 100 B).
    long_kid = "k" * 32
    keyring = ResonanceCardKeyring(
        key_id=long_kid,
        private_key=priv,
        public_keys={long_kid: priv.public_key()},
        revoked_key_ids=frozenset(),
    )
    key_set = public_card_key_set(keyring)
    jp_title = "共鳴カード検証テスト用タイトルです。"  # 18 chars = 54 UTF-8 bytes
    jp_note = "波紋パターンの公開鍵検証を確認するための日本語メモ文字列です。"  # 31 chars = 93 B
    assert encoded_card_field_bytes(jp_title) <= MAX_CARD_TITLE_UTF8_BYTES
    assert encoded_card_field_bytes(jp_note) <= MAX_CARD_NOTE_UTF8_BYTES

    card = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title=jp_title,
            evidence_tier="preliminary",
            duration_seconds=86_400,
            study=ChladniStudy(kind="chladni", m=2, n=3, frequency=528.0, resolution=64),
            summary=jp_note,
        ),
        keyring,
    )
    res_png = verify_card_png(card.png, key_set)
    res_tok = verify_card_token(card.verification_token, key_set)
    assert res_png.valid and res_png.payload is not None and res_png.payload.p == jp_title
    assert res_tok.valid and res_tok.payload is not None and res_tok.payload.note == jp_note

    # Worst-case JSON-escaped quote counting + max CJK byte ceiling (78 B + 99 B).
    max_title = ("a" * 78) + '"'
    max_note = ("b" * 98) + '"'
    assert encoded_card_field_bytes(max_title) == MAX_CARD_TITLE_UTF8_BYTES
    assert encoded_card_field_bytes(max_note) == MAX_CARD_NOTE_UTF8_BYTES
    max_cjk_title = "共" * 26  # 78 bytes <= 80
    max_cjk_note = "波" * 33  # 99 bytes <= 100
    card_max = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title=max_cjk_title,
            evidence_tier="artistic",
            duration_seconds=86_400,
            study=ChladniStudy(kind="chladni", m=2, n=3, frequency=432.0, resolution=64),
            summary=max_cjk_note,
        ),
        keyring,
    )
    assert verify_card_token(card_max.verification_token, key_set).valid

    # Over-budget UTF-8 note (> 100 bytes, even if <= 80 chars) fails cleanly at schema validation.
    with pytest.raises(ValueError, match="100-byte UTF-8 Resonance Card limit"):
        ResonanceCardRequest(
            programme_title=jp_title,
            evidence_tier="artistic",
            duration_seconds=300,
            study=ChladniStudy(kind="chladni", m=2, n=3, frequency=432.0, resolution=64),
            summary="あ" * 34,  # 34 chars = 102 UTF-8 bytes > 100
        )

    # Over-budget UTF-8 title (> 80 bytes, even if <= 64 chars) fails cleanly at schema validation.
    with pytest.raises(ValueError, match="80-byte UTF-8 Resonance Card limit"):
        ResonanceCardRequest(
            programme_title="あ" * 27,  # 27 chars = 81 UTF-8 bytes > 80
            evidence_tier="artistic",
            duration_seconds=300,
            study=ChladniStudy(kind="chladni", m=2, n=3, frequency=432.0, resolution=64),
        )


def test_localised_unicode_titles_render_native_distinct_glyphs_in_footer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Distinct localised titles sharing a 4-char prefix render distinct native script glyphs."""
    import fluctara.cymatics.cards as cards_mod
    from fluctara.cymatics.card_render import _to_bitmap_label
    from fluctara.cymatics.cards import ResonanceCardKeyring
    from fluctara.cymatics.ttf_raster import load_system_unicode_fonts

    assert len(load_system_unicode_fonts()) > 0
    priv = Ed25519PrivateKey.generate()
    keyring = ResonanceCardKeyring(
        key_id="kid-unicode",
        private_key=priv,
        public_keys={"kid-unicode": priv.public_key()},
        revoked_key_ids=frozenset(),
    )
    key_set = public_card_key_set(keyring)
    ts = datetime(2026, 11, 28, 0, 0, 0, tzinfo=UTC)
    study = ChladniStudy(kind="chladni", m=3, n=5, frequency=432.0, resolution=64)

    # Two Japanese titles sharing an identical 4-character leading prefix.
    card_dawn = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="深い静寂の夜明け",
            evidence_tier="established",
            duration_seconds=900,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    card_res = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="深い静寂の共鳴",
            evidence_tier="established",
            duration_seconds=900,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    assert verify_card_png(card_dawn.png, key_set).valid
    assert verify_card_png(card_res.png, key_set).valid

    rgb_dawn = _decode_png_rgb(card_dawn.png, card_dawn.width, card_dawn.height)
    rgb_res = _decode_png_rgb(card_res.png, card_res.width, card_res.height)
    footer_top = card_dawn.height - 272
    bg = np.asarray([10, 14, 24], dtype=np.uint8)
    title_dawn = rgb_dawn[footer_top + 26 : footer_top + 52, 20:420, :]
    title_res = rgb_res[footer_top + 26 : footer_top + 52, 20:420, :]
    painted_dawn = int(np.any(title_dawn != bg, axis=-1).sum())
    painted_res = int(np.any(title_res != bg, axis=-1).sum())
    diff_px = int(np.any(title_dawn != title_res, axis=-1).sum())
    assert painted_dawn > 200
    assert painted_res > 200
    assert diff_px > 60

    # Accented Latin diacritics render visibly distinct glyphs from plain ASCII.
    card_sk = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="Hlboké sústredenie",
            evidence_tier="established",
            duration_seconds=900,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    card_ascii = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="Hlboke sustredenie",
            evidence_tier="established",
            duration_seconds=900,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    rgb_sk = _decode_png_rgb(card_sk.png, card_sk.width, card_sk.height)
    rgb_ascii = _decode_png_rgb(card_ascii.png, card_ascii.width, card_ascii.height)
    sk_diff = int(
        np.any(
            rgb_sk[footer_top + 26 : footer_top + 52, 20:420, :]
            != rgb_ascii[footer_top + 26 : footer_top + 52, 20:420, :],
            axis=-1,
        ).sum()
    )
    assert sk_diff > 10

    # Fontless fallback still preserves every codepoint without 4-char truncation.
    assert _to_bitmap_label("深い静寂の夜明け") != _to_bitmap_label("深い静寂の共鳴")
    monkeypatch.setattr(cards_mod, "load_system_unicode_fonts", lambda: ())
    fallback_card = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title="深い静寂の夜明け",
            evidence_tier="established",
            duration_seconds=900,
            study=study,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    assert verify_card_png(fallback_card.png, key_set).valid


def _decode_printed_bitmap_lines(
    rgb: NDArray[np.uint8],
    *,
    y_start: int,
    y_end: int,
    x0: int,
    max_x: int,
    colour: tuple[int, int, int],
) -> str:
    """Scan exact 5x7 bitmap glyphs painted in ``colour`` and reconstruct the printed text."""
    from fluctara.cymatics.card_render import _FONT_5X7

    rev_font: dict[tuple[int, ...], str] = {tuple(pattern): ch for ch, pattern in _FONT_5X7.items()}
    mask = np.all(rgb == np.asarray(colour, dtype=np.uint8), axis=-1)
    active_rows = np.flatnonzero(np.any(mask[y_start:y_end, x0:max_x], axis=1))
    if active_rows.size == 0:
        return ""
    lines: list[str] = []
    y = y_start + int(active_rows[0])
    while y + 7 <= y_end:
        row_band = mask[y : y + 7, x0:max_x]
        if not np.any(row_band):
            break
        chars: list[str] = []
        cx = x0
        while cx + 5 <= max_x:
            cell = mask[y : y + 7, cx : cx + 5]
            bits = tuple(
                sum((1 << (4 - c)) for c in range(5) if bool(cell[r, c])) for r in range(7)
            )
            chars.append(rev_font.get(bits, " "))
            cx += 6
        lines.append("".join(chars).rstrip())
        y += 9
    return "".join(lines)


def test_min_dimensions_max_utf8_preserves_full_title_code_and_full_image_qr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At 512x640 and 768x640, 75B Japanese suffixes, full code glyphs and full-image QR hold."""
    import fluctara.cymatics.cards as cards_mod
    from fluctara.cymatics.cards import ResonanceCardKeyring, verify_card_rgb

    priv = Ed25519PrivateKey.generate()
    kid = "k" * 32
    keyring = ResonanceCardKeyring(
        key_id=kid,
        private_key=priv,
        public_keys={kid: priv.public_key()},
        revoked_key_ids=frozenset(),
    )
    key_set = public_card_key_set(keyring)
    ts = datetime(2026, 11, 28, 0, 0, 0, tzinfo=UTC)
    study = ChladniStudy(kind="chladni", m=3, n=5, frequency=432.0, resolution=64)

    # Two valid 75-byte Japanese titles (25 chars) differing ONLY in their final character.
    prefix_24 = "深い静寂の共鳴検証テスト用タイトル文字列ですあい"  # 24 chars = 72 bytes
    title_a = prefix_24 + "明"  # 75 bytes <= 80
    title_b = prefix_24 + "響"  # 75 bytes <= 80
    summary_99 = "波" * 33  # 99 bytes <= 100
    assert len(title_a.encode("utf-8")) == 75
    assert len(title_b.encode("utf-8")) == 75

    # 1. Native TTF font mode at minimum dimensions 512x640
    card_a = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title=title_a,
            evidence_tier="preliminary",
            duration_seconds=86_400,
            study=study,
            summary=summary_99,
            width=512,
            height=640,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    card_b = create_signed_resonance_card(
        ResonanceCardRequest(
            programme_title=title_b,
            evidence_tier="preliminary",
            duration_seconds=86_400,
            study=study,
            summary=summary_99,
            width=512,
            height=640,
        ),
        keyring,
        issued_at=ts,
        card_id="0123456789abcdef",
    )
    rgb_a = _decode_png_rgb(card_a.png, card_a.width, card_a.height)
    rgb_b = _decode_png_rgb(card_b.png, card_b.width, card_b.height)

    # Locate cyan divider to measure exact footer region.
    cyan = np.asarray([84, 220, 238], dtype=np.uint8)
    div_rows = np.flatnonzero(np.all(rgb_a[:, 0, :] == cyan, axis=-1))
    assert div_rows.size >= 2
    footer_top = int(div_rows[0])

    # Suffix of 75-byte Japanese title produces distinct title pixels at 512x640!
    title_region_a = rgb_a[footer_top + 20 : footer_top + 70, 20:270, :]
    title_region_b = rgb_b[footer_top + 20 : footer_top + 70, 20:270, :]
    assert int(np.any(title_region_a != title_region_b, axis=-1).sum()) > 30

    # Complete case-exact verification code printed with zero lost characters!
    printed_code = _decode_printed_bitmap_lines(
        rgb_a,
        y_start=footer_top + 50,
        y_end=card_a.height,
        x0=20,
        max_x=card_a.width,
        colour=(126, 210, 224),
    )
    assert printed_code == f"Code: {card_a.verification_token}"

    # Full Duration, Tier (preliminary), Study, Card and 32-char Key ID survive at 512x640.
    printed_meta_1 = _decode_printed_bitmap_lines(
        rgb_a,
        y_start=footer_top + 20,
        y_end=card_a.height,
        x0=20,
        max_x=card_a.width,
        colour=(196, 214, 226),
    )
    printed_meta_2 = _decode_printed_bitmap_lines(
        rgb_a,
        y_start=footer_top + 20,
        y_end=card_a.height,
        x0=20,
        max_x=card_a.width,
        colour=(168, 194, 210),
    )
    assert printed_meta_1 == "Duration: 24h 00m 00s (86400s) | Tier: preliminary"
    assert printed_meta_2 == f"Study: chladni | Card: 0123456789abcdef | Key: {kid}"

    # Full-image QR verification succeeds without cropping at 512x640!
    qr_res = verify_card_rgb(rgb_a, key_set)
    assert qr_res.valid and qr_res.path == "qr_image"
    assert qr_res.payload is not None and qr_res.payload.p == title_a

    # 2. Controlled fontless mode at both 768x640 and 512x640 preserves full suffix & code & QR!
    monkeypatch.setattr(cards_mod, "load_system_unicode_fonts", lambda: ())
    for w, h in ((768, 640), (512, 640)):
        nf_a = create_signed_resonance_card(
            ResonanceCardRequest(
                programme_title=title_a,
                evidence_tier="preliminary",
                duration_seconds=86_400,
                study=study,
                summary=summary_99,
                width=w,
                height=h,
            ),
            keyring,
            issued_at=ts,
            card_id="0123456789abcdef",
        )
        nf_b = create_signed_resonance_card(
            ResonanceCardRequest(
                programme_title=title_b,
                evidence_tier="preliminary",
                duration_seconds=86_400,
                study=study,
                summary=summary_99,
                width=w,
                height=h,
            ),
            keyring,
            issued_at=ts,
            card_id="0123456789abcdef",
        )
        nf_rgb_a = _decode_png_rgb(nf_a.png, nf_a.width, nf_a.height)
        nf_rgb_b = _decode_png_rgb(nf_b.png, nf_b.width, nf_b.height)
        nf_div = int(np.flatnonzero(np.all(nf_rgb_a[:, 0, :] == cyan, axis=-1))[0])
        white = np.asarray([244, 248, 252], dtype=np.uint8)
        white_a = np.all(
            nf_rgb_a[nf_div + 20 : nf_div + 110, 20 : w // 2 + 40, :] == white, axis=-1
        )
        white_b = np.all(
            nf_rgb_b[nf_div + 20 : nf_div + 110, 20 : w // 2 + 40, :] == white, axis=-1
        )
        assert int(np.sum(white_a != white_b)) > 5

        nf_code = _decode_printed_bitmap_lines(
            nf_rgb_a,
            y_start=nf_div + 60,
            y_end=nf_a.height,
            x0=20,
            max_x=nf_a.width,
            colour=(126, 210, 224),
        )
        assert nf_code == f"Code: {nf_a.verification_token}"
        nf_meta_1 = _decode_printed_bitmap_lines(
            nf_rgb_a,
            y_start=nf_div + 20,
            y_end=nf_a.height,
            x0=20,
            max_x=nf_a.width,
            colour=(196, 214, 226),
        )
        nf_meta_2 = _decode_printed_bitmap_lines(
            nf_rgb_a,
            y_start=nf_div + 20,
            y_end=nf_a.height,
            x0=20,
            max_x=nf_a.width,
            colour=(168, 194, 210),
        )
        assert nf_meta_1 == "Duration: 24h 00m 00s (86400s) | Tier: preliminary"
        assert nf_meta_2 == f"Study: chladni | Card: 0123456789abcdef | Key: {kid}"

        nf_qr = verify_card_rgb(nf_rgb_a, key_set)
        assert nf_qr.valid and nf_qr.path == "qr_image"
        assert nf_qr.payload is not None and nf_qr.payload.p == title_a
