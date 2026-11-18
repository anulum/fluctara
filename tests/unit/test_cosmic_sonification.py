# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Provenance-Preserving Sonification Compiler
"""Public compiler tests for deterministic, bounded sonification packages."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.cosmic.provenance import (
    AvailabilityStatus,
    CacheStatus,
    CosmicDataLayer,
    CosmicRecord,
    CosmicTimeContext,
    FreshnessContext,
    TimeScale,
)
from fluctara.cosmic.sonification import (
    AudibleParameter,
    DimensionMapping,
    MissingPolicy,
    OutlierPolicy,
    Scaling,
    SonificationCompileRequest,
    SonificationConfig,
    SonificationDataset,
    SonificationRenderError,
    StalePolicy,
    UncertaintyPolicy,
    compile_sonification,
    sonification_schema_bundle,
)
from fluctara.cosmic.sonification import (
    SonificationPoint as _SonificationPoint,
)


class SonificationPoint(_SonificationPoint):
    """Test convenience retaining explicit production provenance in serialisation."""

    source_record_ids: tuple[str, ...] = ("annotation:test:1",)


@pytest.fixture(autouse=True)
def _use_python_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the supported fallback unless a test installs an explicit Rust double."""

    monkeypatch.setitem(sys.modules, "fluctara_engine", SimpleNamespace())


def _record(*, stale: bool = False, record_id: str = "annotation:test:1") -> CosmicRecord:
    generated = datetime(2026, 8, 25, tzinfo=UTC)
    return CosmicRecord(
        record_id=record_id,
        subject_id="test-subject",
        layer=CosmicDataLayer.USER_ANNOTATION,
        source_id="user:test",
        time=CosmicTimeContext(epoch="observation", time_scale=TimeScale.UTC),
        interpretive_data={"description": "owner-supplied test values"},
        freshness=FreshnessContext(
            generated_at=generated,
            valid_until=generated + timedelta(hours=1) if stale else None,
            cache_status=CacheStatus.STALE if stale else CacheStatus.IMMUTABLE_SNAPSHOT,
            availability=AvailabilityStatus.STALE if stale else AvailabilityStatus.CACHED_OFFLINE,
            offline_available=True,
        ),
        provenance_note="Synthetic unit-test provenance; no external measurement claim.",
    )


def _request(
    *,
    points: tuple[SonificationPoint, ...] | None = None,
    mappings: tuple[DimensionMapping, ...] | None = None,
    stale: bool = False,
    stale_policy: StalePolicy = StalePolicy.REJECT,
) -> SonificationCompileRequest:
    if points is None:
        points = (
            SonificationPoint(
                time_offset_ns=0,
                values={"brightness": 0.0, "energy": 0.25, "position": -1.0},
                uncertainties={"brightness": 0.0},
            ),
            SonificationPoint(
                time_offset_ns=1_000_000_000,
                values={"brightness": 0.5, "energy": 0.5, "position": 0.0},
                uncertainties={"brightness": 0.25},
            ),
            SonificationPoint(
                time_offset_ns=2_000_000_000,
                values={"brightness": 1.0, "energy": 1.0, "position": 1.0},
                uncertainties={"brightness": 0.5},
            ),
        )
    if mappings is None:
        mappings = (
            DimensionMapping(
                mapping_id="pitch",
                dimension_id="brightness",
                parameter=AudibleParameter.FREQUENCY_HZ,
                input_minimum=0.0,
                input_maximum=1.0,
                output_minimum=220.0,
                output_maximum=440.0,
                uncertainty_policy=UncertaintyPolicy.ATTENUATE_AMPLITUDE,
                uncertainty_maximum=1.0,
            ),
            DimensionMapping(
                mapping_id="level",
                dimension_id="energy",
                parameter=AudibleParameter.AMPLITUDE,
                input_minimum=0.0,
                input_maximum=1.0,
                output_minimum=0.05,
                output_maximum=0.2,
            ),
            DimensionMapping(
                mapping_id="pan",
                dimension_id="position",
                parameter=AudibleParameter.STEREO_PAN,
                input_minimum=-1.0,
                input_maximum=1.0,
                output_minimum=-1.0,
                output_maximum=1.0,
            ),
        )
    return SonificationCompileRequest(
        compiled_at=datetime(2026, 8, 26, tzinfo=UTC),
        dataset=SonificationDataset(
            dataset_id="dataset.demo",
            dataset_version="1",
            source_records=(_record(stale=stale),),
            points=points,
        ),
        config=SonificationConfig(
            sample_rate_hz=8_000,
            frames_per_point=800,
            mappings=mappings,
            stale_policy=stale_policy,
        ),
    )


def test_compile_is_deterministic_quality_gated_and_self_explanatory() -> None:
    request = _request()
    first = compile_sonification(request)
    second = compile_sonification(request)
    assert first.archive == second.archive
    assert first.archive_sha256 == hashlib.sha256(first.archive).hexdigest()
    assert first.ir.events[0].frequency_hz == 220.0
    assert first.ir.events[1].frequency_hz == 330.0
    assert first.ir.events[1].amplitude == pytest.approx(0.125 * 0.75)
    assert first.ir.events[2].stereo_pan == 1.0
    assert first.receipt["quality_passed"] is True
    assert first.receipt["renderer_backend"] == "python-f64-f32-v1"
    assert first.passport["accessibility"]["autoplay"] is False
    assert "not evidence" in first.passport["authority"]
    assert first.passport["time_compression"] == {
        "source_span_ns": 2_000_000_000,
        "audition_duration_seconds": 0.3,
        "seconds_per_point": 0.1,
    }

    with zipfile.ZipFile(io.BytesIO(first.archive)) as archive:
        assert archive.namelist() == sorted(
            [
                "audition.wav",
                "audition_transcript.txt",
                "build_receipt.json",
                "mapping_passport.json",
                "quality_receipt.json",
                "sonification_ir.json",
            ]
        )
        assert archive.read("audition.wav") == first.wav_bytes
        assert json.loads(archive.read("build_receipt.json")) == first.receipt
        assert json.loads(archive.read("mapping_passport.json")) == first.passport
        transcript = archive.read("audition_transcript.txt").decode()
        assert "Audition only" in transcript
        assert "Point 3: 440.000000 Hz" in transcript


def test_log_scaling_clipping_missingness_and_uncertainty_are_explicit() -> None:
    points = (
        SonificationPoint(
            time_offset_ns=0,
            values={"pitch": 1.0, "level": 0.5},
            uncertainties={"level": 0.0},
        ),
        SonificationPoint(
            time_offset_ns=1,
            values={"pitch": 1000.0, "level": None},
        ),
        SonificationPoint(
            time_offset_ns=2,
            values={"pitch": None, "level": 1.0},
            uncertainties={"level": 2.0},
        ),
    )
    mappings = (
        DimensionMapping(
            mapping_id="log-pitch",
            dimension_id="pitch",
            parameter=AudibleParameter.FREQUENCY_HZ,
            scaling=Scaling.LOG10,
            input_minimum=1.0,
            input_maximum=100.0,
            output_minimum=100.0,
            output_maximum=500.0,
            outlier_policy=OutlierPolicy.CLIP,
            missing_policy=MissingPolicy.HOLD_PREVIOUS,
        ),
        DimensionMapping(
            mapping_id="uncertain-level",
            dimension_id="level",
            parameter=AudibleParameter.AMPLITUDE,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=0.05,
            output_maximum=0.2,
            missing_policy=MissingPolicy.SILENCE,
            uncertainty_policy=UncertaintyPolicy.ATTENUATE_AMPLITUDE,
            uncertainty_maximum=1.0,
        ),
    )
    package = compile_sonification(_request(points=points, mappings=mappings))
    first, second, third = package.ir.events
    assert first.frequency_hz == 100.0
    assert second.frequency_hz == 500.0
    assert second.clipped_dimensions == ("pitch",)
    assert second.missing_dimensions == ("level",)
    assert second.amplitude == 0.0
    assert third.frequency_hz == 500.0
    assert third.missing_dimensions == ("pitch",)
    assert third.uncertainty_attenuation == 0.0
    assert (
        "missing=level"
        in zipfile.ZipFile(io.BytesIO(package.archive)).read("audition_transcript.txt").decode()
    )
    assert (
        "clipped=pitch"
        in zipfile.ZipFile(io.BytesIO(package.archive)).read("audition_transcript.txt").decode()
    )


def test_stale_policy_and_fail_closed_mapping_paths() -> None:
    labelled = compile_sonification(
        _request(stale=True, stale_policy=StalePolicy.LABEL_AND_COMPILE)
    )
    assert labelled.passport["stale_record_ids"] == ["annotation:test:1"]
    with pytest.raises(ValueError, match="stale source records rejected"):
        compile_sonification(_request(stale=True))

    outlier_mapping = (
        DimensionMapping(
            mapping_id="pitch",
            dimension_id="brightness",
            parameter=AudibleParameter.FREQUENCY_HZ,
            input_minimum=0.1,
            input_maximum=0.9,
            output_minimum=220.0,
            output_maximum=440.0,
            outlier_policy=OutlierPolicy.REJECT,
        ),
    )
    with pytest.raises(ValueError, match="outlier rejected"):
        compile_sonification(_request(mappings=outlier_mapping))

    missing_first = (
        SonificationPoint(time_offset_ns=0, values={"brightness": None}),
        SonificationPoint(time_offset_ns=1, values={"brightness": 0.5}),
    )
    hold = (
        DimensionMapping(
            mapping_id="pitch",
            dimension_id="brightness",
            parameter=AudibleParameter.FREQUENCY_HZ,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=220.0,
            output_maximum=440.0,
            missing_policy=MissingPolicy.HOLD_PREVIOUS,
        ),
    )
    with pytest.raises(ValueError, match="cannot hold"):
        compile_sonification(_request(points=missing_first, mappings=hold))

    silent = (
        DimensionMapping(
            mapping_id="pitch",
            dimension_id="brightness",
            parameter=AudibleParameter.FREQUENCY_HZ,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=220.0,
            output_maximum=440.0,
        ),
        DimensionMapping(
            mapping_id="level",
            dimension_id="energy",
            parameter=AudibleParameter.AMPLITUDE,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=0.0,
            output_maximum=0.0,
        ),
    )
    with pytest.raises(ValueError, match="entirely silent"):
        compile_sonification(_request(mappings=silent))

    ordered_points = (
        SonificationPoint(
            time_offset_ns=0,
            values={"brightness": None, "energy": 1.0},
        ),
        SonificationPoint(
            time_offset_ns=1,
            values={"brightness": 0.5, "energy": 1.0},
        ),
    )
    ordered_mappings = (
        DimensionMapping(
            mapping_id="pitch",
            dimension_id="brightness",
            parameter=AudibleParameter.FREQUENCY_HZ,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=220.0,
            output_maximum=440.0,
        ),
        DimensionMapping(
            mapping_id="level",
            dimension_id="energy",
            parameter=AudibleParameter.AMPLITUDE,
            input_minimum=0.0,
            input_maximum=1.0,
            output_minimum=0.0,
            output_maximum=0.1,
        ),
    )
    ordered = compile_sonification(_request(points=ordered_points, mappings=ordered_mappings))
    assert ordered.ir.events[0].amplitude == 0.0
    assert ordered.ir.events[1].amplitude == 0.1


@pytest.mark.parametrize(
    ("factory", "message"),
    [
        (
            lambda: SonificationPoint(
                time_offset_ns=0, values={"a": 1.0}, uncertainties={"b": 0.1}
            ),
            "uncertainty keys",
        ),
        (
            lambda: SonificationDataset(
                dataset_id="d",
                dataset_version="1",
                source_records=(_record(), _record()),
                points=(
                    SonificationPoint(time_offset_ns=0, values={"a": 1.0}),
                    SonificationPoint(time_offset_ns=1, values={"a": 2.0}),
                ),
            ),
            "identifiers must be unique",
        ),
        (
            lambda: SonificationDataset(
                dataset_id="d",
                dataset_version="1",
                source_records=(_record(),),
                points=(
                    SonificationPoint(time_offset_ns=1, values={"a": 1.0}),
                    SonificationPoint(time_offset_ns=0, values={"a": 2.0}),
                ),
            ),
            "strictly ascending",
        ),
        (
            lambda: SonificationDataset(
                dataset_id="d",
                dataset_version="1",
                source_records=(_record(),),
                points=(
                    SonificationPoint(time_offset_ns=0, values={"a": 1.0}),
                    SonificationPoint(time_offset_ns=1, values={"b": 2.0}),
                ),
            ),
            "same explicit dimension",
        ),
    ],
)
def test_dataset_validators_fail_closed(factory: Any, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        factory()


def test_point_source_references_are_explicit_unique_and_resolved() -> None:
    with pytest.raises(ValidationError, match="Field required"):
        _SonificationPoint.model_validate({"time_offset_ns": 0, "values": {"a": 1.0}})
    with pytest.raises(ValidationError, match="unique and ascending"):
        _SonificationPoint(
            time_offset_ns=0,
            source_record_ids=("annotation:test:1", "annotation:test:1"),
            values={"a": 1.0},
        )
    with pytest.raises(
        ValidationError, match=r"unknown source records: annotation:missing:1 \[type=value_error"
    ):
        SonificationDataset(
            dataset_id="d",
            dataset_version="1",
            source_records=(_record(),),
            points=(
                _SonificationPoint(
                    time_offset_ns=0,
                    source_record_ids=("annotation:missing:1",),
                    values={"a": 1.0},
                ),
                _SonificationPoint(
                    time_offset_ns=1,
                    source_record_ids=("annotation:missing:1",),
                    values={"a": 2.0},
                ),
            ),
        )


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"input_minimum": 1.0, "input_maximum": 1.0}, "input maximum"),
        ({"output_minimum": 400.0, "output_maximum": 300.0}, "output maximum"),
        ({"scaling": "log10", "input_minimum": 0.0}, "positive input"),
        ({"output_minimum": 20.0}, "output must stay"),
        ({"uncertainty_policy": "attenuate_amplitude"}, "uncertainty_maximum"),
        ({"uncertainty_maximum": 1.0}, "uncertainty_maximum"),
    ],
)
def test_mapping_validators_fail_closed(patch: dict[str, Any], message: str) -> None:
    payload: dict[str, Any] = {
        "mapping_id": "pitch",
        "dimension_id": "value",
        "parameter": "frequency_hz",
        "input_minimum": 0.0,
        "input_maximum": 1.0,
        "output_minimum": 220.0,
        "output_maximum": 440.0,
    }
    with pytest.raises(ValidationError, match=message):
        DimensionMapping.model_validate(payload | patch)


def test_request_and_config_validators_fail_closed() -> None:
    pitch = DimensionMapping(
        mapping_id="same",
        dimension_id="brightness",
        parameter=AudibleParameter.FREQUENCY_HZ,
        input_minimum=0.0,
        input_maximum=1.0,
        output_minimum=220.0,
        output_maximum=440.0,
    )
    duplicate_parameter = pitch.model_copy(update={"mapping_id": "other"})
    with pytest.raises(ValidationError, match="mapped only once"):
        SonificationConfig(mappings=(pitch, duplicate_parameter))
    amplitude = DimensionMapping(
        mapping_id="same",
        dimension_id="energy",
        parameter=AudibleParameter.AMPLITUDE,
        input_minimum=0.0,
        input_maximum=1.0,
        output_minimum=0.0,
        output_maximum=0.2,
    )
    with pytest.raises(ValidationError, match="frequency_hz mapping"):
        SonificationConfig(mappings=(amplitude,))
    with pytest.raises(ValidationError, match="identifiers must be unique"):
        SonificationConfig(mappings=(pitch, amplitude))

    payload = _request().model_dump(mode="json")
    payload["compiled_at"] = "2026-08-26T12:00:00"
    with pytest.raises(ValidationError, match="explicit UTC offset"):
        SonificationCompileRequest.model_validate(payload)
    payload = _request().model_dump(mode="json")
    payload["config"]["mappings"][0]["dimension_id"] = "absent"
    with pytest.raises(ValidationError, match=r"absent from dataset: absent \[type=value_error"):
        SonificationCompileRequest.model_validate(payload)
    points = tuple(
        SonificationPoint(time_offset_ns=index, values={"brightness": 0.5}) for index in range(16)
    )
    oversized = _request(points=points, mappings=(pitch,))
    with pytest.raises(ValidationError, match="1500000"):
        SonificationCompileRequest(
            compiled_at=oversized.compiled_at,
            dataset=oversized.dataset,
            config=SonificationConfig(
                sample_rate_hz=48_000,
                frames_per_point=96_000,
                mappings=(pitch,),
            ),
        )


def test_schema_bundle_is_versioned_and_closed() -> None:
    bundle = sonification_schema_bundle()
    assert bundle["request_schema_id"] == "fluctara.cosmic-sonification-request.v1"
    assert bundle["ir_schema_id"] == "fluctara.cosmic-sonification-ir.v1"
    assert bundle["request"]["additionalProperties"] is False
    assert bundle["ir"]["additionalProperties"] is False
    schema = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "schemas/fluctara.cosmic-sonification.v1.schema.json"
        ).read_text()
    )
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        _request().model_dump(mode="json")
    )


def test_rust_boundary_is_verified_before_package_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def rust_render(request_json: str) -> tuple[list[list[float]], str]:
        request = json.loads(request_json)
        frames = request["frames_per_event"] * len(request["events"])
        channels = np.zeros((2, frames), dtype=np.float32)
        channels[0, 10] = 0.01
        channels[1, 10] = 0.01
        frame_major = channels.T.astype("<f4")
        manifest = {
            "schema_version": "fluctara.sonification-render.v1",
            "renderer_version": "fluctara-sinusoidal-linear-v1",
            "sample_rate_hz": request["sample_rate_hz"],
            "channels": 2,
            "frames": frames,
            "pcm_sha256": hashlib.sha256(frame_major.tobytes()).hexdigest(),
        }
        return channels.tolist(), json.dumps(manifest)

    monkeypatch.setitem(
        sys.modules,
        "fluctara_engine",
        SimpleNamespace(py_render_sonification=rust_render),
    )
    package = compile_sonification(_request())
    assert package.receipt["renderer_backend"] == "rust-f32-v1"

    def wrong_shape(request_json: str) -> tuple[list[list[float]], str]:
        del request_json
        return [[0.0], [0.0]], "{}"

    monkeypatch.setitem(
        sys.modules,
        "fluctara_engine",
        SimpleNamespace(py_render_sonification=wrong_shape),
    )
    with pytest.raises(SonificationRenderError, match="unexpected PCM shape"):
        compile_sonification(_request())

    def native_refusal(request_json: str) -> tuple[list[list[float]], str]:
        del request_json
        raise ValueError("invalid sonification request: missing field `events`")

    monkeypatch.setitem(
        sys.modules,
        "fluctara_engine",
        SimpleNamespace(py_render_sonification=native_refusal),
    )
    with pytest.raises(SonificationRenderError) as refused:
        compile_sonification(_request())
    # A native refusal of a validated request is a renderer fault, never a caller 422.
    assert not isinstance(refused.value, ValueError)
    assert isinstance(refused.value, RuntimeError)
    assert str(refused.value) == (
        "Rust renderer refused a validated request: "
        "invalid sonification request: missing field `events`"
    )

    def unreadable_manifest(request_json: str) -> tuple[list[list[float]], str]:
        request = json.loads(request_json)
        frames = request["frames_per_event"] * len(request["events"])
        return [[0.0] * frames, [0.0] * frames], "{not json"

    monkeypatch.setitem(
        sys.modules,
        "fluctara_engine",
        SimpleNamespace(py_render_sonification=unreadable_manifest),
    )
    with pytest.raises(SonificationRenderError, match="refused a validated request"):
        compile_sonification(_request())

    def wrong_manifest(request_json: str) -> tuple[list[list[float]], str]:
        request = json.loads(request_json)
        frames = request["frames_per_event"] * len(request["events"])
        return [[0.0] * frames, [0.0] * frames], "{}"

    monkeypatch.setitem(
        sys.modules,
        "fluctara_engine",
        SimpleNamespace(py_render_sonification=wrong_manifest),
    )
    with pytest.raises(SonificationRenderError, match="does not bind"):
        compile_sonification(_request())


def test_receipts_change_when_mapping_or_source_changes() -> None:
    first = compile_sonification(_request())
    request = _request()
    changed_record = _record().model_copy(update={"provenance_note": "Changed provenance."})
    changed = request.model_copy(
        update={"dataset": request.dataset.model_copy(update={"source_records": (changed_record,)})}
    )
    second = compile_sonification(changed)
    assert first.passport["dataset_sha256"] != second.passport["dataset_sha256"]
    assert first.receipt["receipt_sha256"] != second.receipt["receipt_sha256"]
