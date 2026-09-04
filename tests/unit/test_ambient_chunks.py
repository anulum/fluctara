# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient wire and native error tests
"""Native packet integrity and strict allocation contracts."""

from __future__ import annotations

import importlib
import json
import struct
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from fluctara.audio import ambient_chunks
from fluctara.audio.ambient_chunks import AmbientChunkError, render_ambient_chunk
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams
from fluctara.contracts.ambient_playback import AmbientChunkHeader, AmbientChunkRequest

FIXTURE = Path(__file__).parents[1] / "fixtures" / "ambient_chunks_v1.json"


def test_published_schemas_match_runtime_and_reject_invalid_fixture() -> None:
    validator_factory = importlib.import_module("jsonschema").Draft202012Validator
    schema_root = Path(__file__).parents[2] / "schemas"
    for name, model in (
        ("fluctara.ambient-chunk-request.v1", AmbientChunkRequest),
        ("fluctara.ambient-chunk.v1", AmbientChunkHeader),
    ):
        schema = json.loads((schema_root / f"{name}.schema.json").read_text())
        validator_factory.check_schema(schema)
        assert {key: value for key, value in schema.items() if key != "$schema"} == (
            model.model_json_schema()
        )
    validator = validator_factory(AmbientChunkRequest.model_json_schema())
    fixture = json.loads(FIXTURE.read_text())
    assert validator.is_valid(fixture["valid"])
    assert not validator.is_valid(fixture["invalid"])
    assert not validator.is_valid(
        {
            **fixture["valid"],
            "sample_rate_hz": 44100,
            "frame_count": 88201,
        }
    )


def request(**updates: object) -> AmbientChunkRequest:
    return AmbientChunkRequest.model_validate(
        {**json.loads(FIXTURE.read_text())["valid"], **updates}
    )


@pytest.mark.parametrize("kind", ["rain", "forest", "stream", "ocean", "wind", "fire", "night"])
@pytest.mark.parametrize("rate", [44100, 48000])
def test_native_packet_is_exact_source_pcm(kind: str, rate: int) -> None:
    pytest.importorskip("fluctara_engine")
    req = request(
        source_id=f"procedural-gentle-{kind}",
        sample_rate_hz=rate,
        frame_count=2 * rate,
        start_frame=rate + 173,
    )
    packet = render_ambient_chunk(req)
    length = struct.unpack_from("<I", packet)[0]
    header = AmbientChunkHeader.model_validate_json(packet[4 : 4 + length])
    payload = packet[4 + length :]
    assert 0 < length <= 65536
    assert header.model_dump(
        include=set(AmbientChunkRequest.model_fields) - {"schema_version"}
    ) == (req.model_dump(exclude={"schema_version"}))
    assert header.kind == kind
    assert header.encoding == "f32le"
    assert header.channels == 1
    assert header.approved_use_window_seconds == 1800
    assert header.pcm_sha256 == sha256(payload).hexdigest()
    pcm, manifest = AudioSynthesizer(rate).procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id=req.source_id, start_frame=req.start_frame, frame_count=req.frame_count
        )
    )
    assert payload == pcm.astype("<f4").tobytes()
    assert len(payload) == req.frame_count * 4
    assert np.isfinite(np.frombuffer(payload, dtype="<f4")).all()
    assert np.max(np.abs(pcm)) > 0
    assert header.seed == str(manifest["source"]["seed"])
    assert header.source_manifest_sha256 == manifest["source"]["source_record_sha256"]
    assert render_ambient_chunk(req) == packet


@pytest.mark.parametrize(
    "updates",
    [
        {"sample_rate_hz": 8000},
        {"sample_rate_hz": True},
        {"frame_count": 0},
        {"sample_rate_hz": 44100, "frame_count": 88201},
        {"frame_count": 96001},
        {"start_frame": -1},
        {"start_frame": 2**53 - 1},
        {"playback_epoch": True},
        {"selection_revision": -1},
        {"frame_count": 1.0},
        {"seed": 42},
        {"source_version": "latest"},
        {"request_id": "a@b"},
        {"schema_version": "v2"},
    ],
)
def test_request_refuses_invalid_contract_before_render(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        request(**updates)


@pytest.mark.parametrize(
    ("updates", "status", "code"),
    [
        ({"source_id": "unknown"}, 404, "ambient_source_unknown"),
        ({"source_version": "9.9.9"}, 404, "ambient_source_unknown"),
        ({"source_version": "0.9.0"}, 410, "ambient_source_inactive"),
        (
            {"start_frame": 1800 * 48000 - 1, "frame_count": 2},
            422,
            "ambient_source_window_exceeded",
        ),
    ],
)
def test_source_failures_are_stable(updates: dict[str, object], status: int, code: str) -> None:
    with pytest.raises(AmbientChunkError) as exc:
        render_ambient_chunk(request(**updates))
    assert (exc.value.status, exc.value.code) == (status, code)


def test_final_source_frame_remains_available() -> None:
    pytest.importorskip("fluctara_engine")
    packet = render_ambient_chunk(request(start_frame=1800 * 48000 - 1, frame_count=1))
    size = struct.unpack_from("<I", packet)[0]
    assert len(packet) == 4 + size + 4


@pytest.mark.parametrize(
    "native_result",
    [
        ([], "{}"),
        ([float("nan")], "{}"),
        ([0.1], "[]"),
        ([0.1], "{}"),
        ([0.1], '{"passed":true}'),
    ],
)
def test_invalid_native_pcm_or_manifest_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    native_result: tuple[list[float], str],
) -> None:
    native = pytest.importorskip("fluctara_engine")
    monkeypatch.setattr(native, "py_build_procedural_soundscape_asset", lambda _: native_result)
    with pytest.raises(AmbientChunkError, match="ambient_renderer_"):
        render_ambient_chunk(request(frame_count=1))


@pytest.mark.parametrize("field", ["seed", "source_record_sha256", "frame_count"])
def test_native_identity_mismatch_is_not_published(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
) -> None:
    native = pytest.importorskip("fluctara_engine")
    pcm, manifest = AudioSynthesizer(48000).procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(source_id="procedural-gentle-rain", frame_count=1)
    )
    if field == "frame_count":
        manifest[field] = 2
    else:
        manifest["source"][field] = "invalid"
    monkeypatch.setattr(
        native,
        "py_build_procedural_soundscape_asset",
        lambda _: (pcm.tolist(), json.dumps(manifest)),
    )
    with pytest.raises(AmbientChunkError, match="ambient_renderer_invalid"):
        render_ambient_chunk(request(frame_count=1))


def test_missing_native_symbol_and_header_budget_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = pytest.importorskip("fluctara_engine")
    with monkeypatch.context() as patch:
        patch.delattr(native, "py_build_procedural_soundscape_asset")
        with pytest.raises(AmbientChunkError, match="ambient_renderer_unavailable"):
            render_ambient_chunk(request(frame_count=1))
    monkeypatch.setattr(ambient_chunks, "MAX_HEADER_BYTES", 1)
    with pytest.raises(AmbientChunkError, match="ambient_header_too_large"):
        render_ambient_chunk(request(frame_count=1))
