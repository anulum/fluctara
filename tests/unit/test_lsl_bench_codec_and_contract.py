# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for LSL Bench Codec and Stream Capture Contract
"""Unit tests covering the ``lsl_chunk_f64le`` binary codec and the
``LslStreamCapture`` / ``LslCapturedChannel`` contract and Draft 2020-12 JSON Schema.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    DeviceSessionCapture,
    LslCapturedChannel,
    LslStreamCapture,
    canonical_device_bench_json,
    device_session_capture_digest,
    parse_device_bench_contract,
)
from fluctara.devices.bench.lsl_codec import (
    LSL_CHUNK_HEADER,
    REPLAY_HOST_BASE_NS,
    channel_specs_from_capture,
    decode_lsl_chunk_payload,
    encode_lsl_chunk_payload,
    lsl_stream_capture_from_metadata,
)
from fluctara.devices.bench.replay import decoded_content_digest
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_xml import LslStreamMetadata, default_lsl_channels

ROOT = Path(__file__).parents[2]
CAPTURE_FIXTURE = ROOT / "tests/fixtures/device_session_capture_v1.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.device-bench.v1.schema.json"


def _seal_capture(payload: dict[str, Any]) -> dict[str, Any]:
    unsigned = dict(payload)
    unsigned["capture_sha256"] = ZERO_DIGEST
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    return payload


def test_lsl_codec_round_trip_and_refusals() -> None:
    """Exercise ``lsl_chunk_f64le`` encoding/decoding and every validation refusal."""
    clock = LslChunkClockState(0.002, 50.0, 1_500_000_000, 1_200_000)
    raw = encode_lsl_chunk_payload(
        [[1.0, 2.0], [3.0, 4.0]], [50.0, 50.004], clock, start_ns=1_000_000_000
    )
    dec = decode_lsl_chunk_payload(raw)
    assert dec.raw_channel_major == [[1.0, 2.0], [3.0, 4.0]]
    assert dec.timestamps == [50.0, 50.004]
    rebuilt_clock = dec.replay_clock_state()
    assert rebuilt_clock is not None
    assert rebuilt_clock.anchor_mono_ns == REPLAY_HOST_BASE_NS + 500_000_000

    nosync = encode_lsl_chunk_payload([[5.0]], [], None, start_ns=0)
    dec_nosync = decode_lsl_chunk_payload(nosync)
    assert dec_nosync.replay_clock_state() is None
    assert dec_nosync.timestamps == []

    with pytest.raises(ValueError, match="at least one channel"):
        encode_lsl_chunk_payload([], [], None, start_ns=0)
    with pytest.raises(ValueError, match="same sample count"):
        encode_lsl_chunk_payload([[1.0, 2.0], [3.0]], [], None, start_ns=0)
    with pytest.raises(ValueError, match="timestamp count"):
        encode_lsl_chunk_payload([[1.0, 2.0]], [1.0], None, start_ns=0)
    with pytest.raises(ValueError, match="shorter than"):
        decode_lsl_chunk_payload(b"\x00" * 10)
    with pytest.raises(ValueError, match="at least one channel"):
        decode_lsl_chunk_payload(LSL_CHUNK_HEADER.pack(0, 1, 0, False, 0.0, 0.0, 0, 0))
    with pytest.raises(ValueError, match="timestamp_count"):
        decode_lsl_chunk_payload(LSL_CHUNK_HEADER.pack(2, 1, 1, False, 0.0, 0.0, 0, 0))
    with pytest.raises(ValueError, match="clock-sync header"):
        decode_lsl_chunk_payload(
            LSL_CHUNK_HEADER.pack(1, 1, 0, True, float("nan"), 0.0, 0, 0) + b"\x00" * 8
        )
    with pytest.raises(ValueError, match="does not match header"):
        decode_lsl_chunk_payload(
            LSL_CHUNK_HEADER.pack(2, 1, 0, False, 0.0, 0.0, 0, 0) + b"\x00" * 8
        )

    meta_bad_rate = LslStreamMetadata(
        "Bad", "EEG", "s", 0.0, 1, channels=default_lsl_channels("EEG", 1)
    )
    with pytest.raises(ValueError, match="positive nominal sample rate"):
        lsl_stream_capture_from_metadata(meta_bad_rate)

    meta_ok = LslStreamMetadata(
        "Good",
        "EEG",
        "s",
        256.0,
        1,
        manufacturer="M",
        model="Mod",
        channels=default_lsl_channels("EEG", 1),
    )
    cap_stream = lsl_stream_capture_from_metadata(meta_ok)
    assert channel_specs_from_capture(cap_stream)[0].channel_id == "lsl.channel.0"

    # Exercise decoded_content_digest LSL branch when source_timestamp_first_ns is absent.
    factory = SignalFrameFactory(
        stream_id="lsl:test",
        source_id="lsl:test",
        source_kind="lsl.eeg",
        channels=[SignalChannel("lsl.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=250.0,
        epoch_id="ep-dig",
        simulated=False,
    )
    frame_partial = factory.build(
        [[1.0]],
        ticks=5000,
        sequence=1,
        extensions={
            "lsl_remote_timestamp_s": 1.0,
            "arrival_monotonic_ns": 5000,
            "source_timestamp_ns": 5010,
        },
    )
    assert decoded_content_digest(frame_partial).startswith("sha256:")


def test_lsl_stream_capture_contract_and_schema_validation() -> None:
    """Validate ``LslStreamCapture`` rules, canonical JSON omission, and Draft 2020-12 schema."""
    base_payload = cast(dict[str, Any], json.loads(CAPTURE_FIXTURE.read_text(encoding="utf-8")))
    # Existing v1 BrainFlow capture canonical JSON must NOT emit lsl_stream.
    bf_capture = parse_device_bench_contract(base_payload)
    assert isinstance(bf_capture, DeviceSessionCapture)
    assert "lsl_stream" not in canonical_device_bench_json(bf_capture)

    # Non-LSL capture carrying lsl_stream is refused.
    stream_dict: dict[str, Any] = {
        "name": "LabEEG",
        "source_id": "lab-eeg-1",
        "stream_type": "EEG",
        "rate_numerator_hz": 256,
        "rate_denominator": 1,
        "channels": [
            {
                "channel_id": "fp1",
                "label": "Fp1",
                "measure_id": "eeg.potential",
                "unit_ucum": "uV",
                "scale_exponent": 6,
            }
        ],
    }
    bad_non_lsl = dict(base_payload, lsl_stream=stream_dict)
    with pytest.raises(ValidationError, match="lsl_stream is only valid"):
        DeviceSessionCapture.model_validate(_seal_capture(bad_non_lsl))

    # LSL capture without lsl_stream is refused.
    bad_lsl = dict(base_payload, payload_encoding="lsl_chunk_f64le")
    with pytest.raises(ValidationError, match="lsl_chunk_f64le captures require lsl_stream"):
        DeviceSessionCapture.model_validate(_seal_capture(bad_lsl))

    # Duplicate channel_ids refused.
    with pytest.raises(ValidationError, match="unique"):
        LslStreamCapture(
            name="Dup",
            source_id="dup",
            stream_type="EEG",
            rate_numerator_hz=256,
            channels=(
                LslCapturedChannel(
                    channel_id="fp1", label="Fp1", measure_id="eeg.potential", unit_ucum="uV"
                ),
                LslCapturedChannel(
                    channel_id="fp1", label="Fp2", measure_id="eeg.potential", unit_ucum="uV"
                ),
            ),
        )

    # Valid LSL capture passes Pydantic + Draft 2020-12 JSON Schema, omitting None fields.
    valid_lsl_payload = _seal_capture(
        dict(base_payload, payload_encoding="lsl_chunk_f64le", lsl_stream=stream_dict)
    )
    valid_lsl = DeviceSessionCapture.model_validate(valid_lsl_payload)
    assert device_session_capture_digest(valid_lsl) == valid_lsl.capture_sha256
    canonical_lsl = canonical_device_bench_json(valid_lsl)
    assert '"manufacturer"' not in canonical_lsl and '"model"' not in canonical_lsl
    assert '"unit_warning_code"' not in canonical_lsl
    jsonschema = importlib.import_module("jsonschema")
    validator = cast(Any, jsonschema.Draft202012Validator)(
        json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    )
    validator.validate(json.loads(canonical_lsl))

    # Unit warning codes validate, serialise cleanly, and enforce unit/scale invariants.
    warned_stream = dict(
        stream_dict,
        manufacturer="BioLab",
        model="Cap64",
        channels=[
            {
                "channel_id": "fp1",
                "label": "Fp1",
                "measure_id": "eeg.potential",
                "unit_ucum": "uV",
                "scale_exponent": 0,
                "unit_warning_code": "lsl_unit_not_declared",
            },
            {
                "channel_id": "raw1",
                "label": "Raw1",
                "measure_id": "eeg.potential",
                "unit_ucum": "1",
                "scale_exponent": 0,
                "unit_warning_code": "lsl_unit_unrecognised",
            },
        ],
    )
    valid_meta = DeviceSessionCapture.model_validate(
        _seal_capture(
            dict(base_payload, payload_encoding="lsl_chunk_f64le", lsl_stream=warned_stream)
        )
    )
    canonical_warned = canonical_device_bench_json(valid_meta)
    assert '"manufacturer":"BioLab"' in canonical_warned
    assert '"unit_warning_code":"lsl_unit_not_declared"' in canonical_warned
    assert '"unit_warning_code":"lsl_unit_unrecognised"' in canonical_warned
    validator.validate(json.loads(canonical_warned))

    with pytest.raises(ValidationError, match="unit_ucum '1' and scale_exponent 0"):
        LslCapturedChannel(
            channel_id="raw1",
            label="Raw1",
            measure_id="eeg.potential",
            unit_ucum="uV",
            scale_exponent=0,
            unit_warning_code="lsl_unit_unrecognised",
        )
    with pytest.raises(ValidationError, match="lsl_unit_not_declared requires scale_exponent 0"):
        LslCapturedChannel(
            channel_id="fp1",
            label="Fp1",
            measure_id="eeg.potential",
            unit_ucum="uV",
            scale_exponent=6,
            unit_warning_code="lsl_unit_not_declared",
        )
