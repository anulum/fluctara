# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Versioned ambient chunk request tests
"""Two request versions on one path, and a bed level the server issues itself."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from fluctara.audio import ambient_chunks
from fluctara.audio.ambient_chunks import AmbientChunkError, render_ambient_chunk
from fluctara.audio.ambient_headroom import max_admissible_bed_gain_db
from fluctara.contracts.ambient_playback import (
    AmbientChunkHeader,
    AmbientChunkHeaderV2,
    AmbientChunkRequest,
    AmbientChunkRequestV2,
    AmbientChunkRequestVersion,
)

FIXTURE_V1 = Path(__file__).parents[1] / "fixtures" / "ambient_chunks_v1.json"
FIXTURE_V2 = Path(__file__).parents[1] / "fixtures" / "ambient_chunks_v2.json"
SCHEMA_ROOT = Path(__file__).parents[2] / "schemas"


def body(**updates: Any) -> dict[str, Any]:
    """Return the valid v2 request body with overrides applied."""
    return {**json.loads(FIXTURE_V2.read_text(encoding="utf-8"))["valid"], **updates}


def carrier(amplitude: float, *, body_type: str = "binaural") -> dict[str, Any]:
    """Return a one-scene carrier at the given amplitude."""
    bodies: dict[str, dict[str, Any]] = {
        "binaural": {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 10.0},
        "noise": {"type": "noise", "color": "pink"},
    }
    return {
        "loop": False,
        "scenes": [
            {
                "duration_ms": 60_000,
                "transition_in_ms": 2_000,
                "transition_curve": "raised-cosine",
                "body": {**bodies[body_type], "amplitude": amplitude},
            }
        ],
    }


def request(**updates: Any) -> AmbientChunkRequestV2:
    """Build a v2 request through the wire path, which strict mode requires."""
    return AmbientChunkRequestV2.model_validate_json(json.dumps(body(**updates)))


def header_of(packet: bytes) -> dict[str, Any]:
    """Return the decoded JSON header of a rendered packet."""
    size = int.from_bytes(packet[:4], "little")
    decoded: dict[str, Any] = json.loads(packet[4 : 4 + size])
    return decoded


class TestPublishedSchemas:
    """A published contract is what another language validates against."""

    def test_the_v2_schemas_match_the_runtime_models(self) -> None:
        """Exact equality, as the other published ambient schemas are held to."""
        validator_factory = importlib.import_module("jsonschema").Draft202012Validator
        for name, model in (
            ("fluctara.ambient-chunk-request.v2", AmbientChunkRequestV2),
            ("fluctara.ambient-chunk.v2", AmbientChunkHeaderV2),
        ):
            schema = json.loads((SCHEMA_ROOT / f"{name}.schema.json").read_text())
            validator_factory.check_schema(schema)
            assert {key: value for key, value in schema.items() if key != "$schema"} == (
                model.model_json_schema()
            )

    def test_the_fixture_is_accepted_and_its_counterpart_refused(self) -> None:
        """The published example must be publishable, and the invalid one truly invalid."""
        validator_factory = importlib.import_module("jsonschema").Draft202012Validator
        fixture = json.loads(FIXTURE_V2.read_text(encoding="utf-8"))
        validator = validator_factory(AmbientChunkRequestV2.model_json_schema())
        assert validator.is_valid(fixture["valid"])
        assert not validator.is_valid(fixture["invalid"])
        with pytest.raises(ValidationError):
            AmbientChunkRequestV2.model_validate_json(json.dumps(fixture["invalid"]))

    def test_the_v1_schemas_are_untouched_by_the_new_version(self) -> None:
        """v1 is published and deployed; adding v2 may not rewrite it."""
        for name, model in (
            ("fluctara.ambient-chunk-request.v1", AmbientChunkRequest),
            ("fluctara.ambient-chunk.v1", AmbientChunkHeader),
        ):
            schema = json.loads((SCHEMA_ROOT / f"{name}.schema.json").read_text())
            assert {key: value for key, value in schema.items() if key != "$schema"} == (
                model.model_json_schema()
            )


class TestVersionCoexistence:
    """Both versions are served from one path, and neither is read as the other."""

    def adapter(self) -> TypeAdapter[Any]:
        """Return the discriminated union the route resolves a body through."""
        return TypeAdapter(AmbientChunkRequestVersion)

    def test_each_version_resolves_to_its_own_model(self) -> None:
        """The declared version selects the model; nothing is inferred from shape."""
        v1 = json.loads(FIXTURE_V1.read_text(encoding="utf-8"))["valid"]
        assert isinstance(self.adapter().validate_json(json.dumps(v1)), AmbientChunkRequest)
        assert isinstance(self.adapter().validate_json(json.dumps(body())), AmbientChunkRequestV2)

    def test_an_unknown_version_is_refused_rather_than_read_as_the_nearest(self) -> None:
        """A client one version ahead must be told no, not served unenforced audio.

        Reading it as the nearest known version is the failure this guards: the
        carrier and level would be dropped as unknown fields and a bed served that
        nothing had checked a level for.
        """
        with pytest.raises(ValidationError):
            self.adapter().validate_json(
                json.dumps(body(schema_version="fluctara.ambient-chunk-request.v3"))
            )

    def test_a_v2_body_is_not_accepted_as_v1(self) -> None:
        """v1 forbids extra fields, so the carrier cannot ride in unnoticed."""
        with pytest.raises(ValidationError):
            AmbientChunkRequest.model_validate_json(
                json.dumps(body(schema_version="fluctara.ambient-chunk-request.v1"))
            )

    def test_an_entry_ramp_may_not_outlast_the_scene_it_belongs_to(self) -> None:
        """A ramp longer than its scene never completes, so the schedule is not real.

        Refused at the contract rather than absorbed by the peak walk: a schedule
        the player could not arm is not a carrier to admit a bed against.
        """
        short = carrier(0.3)
        short["scenes"][0]["duration_ms"] = 500
        short["scenes"][0]["transition_in_ms"] = 501
        with pytest.raises(ValidationError, match="entry transition exceeds"):
            request(carrier=short)

    def test_a_ramp_exactly_filling_its_scene_is_accepted(self) -> None:
        """The boundary itself is legitimate and is not refused."""
        exact = carrier(0.3)
        exact["scenes"][0]["duration_ms"] = 500
        exact["scenes"][0]["transition_in_ms"] = 500
        assert request(carrier=exact).carrier.scenes[0].transition_in_ms == 500

    def test_a_v1_body_is_not_accepted_as_v2(self) -> None:
        """Without a declared carrier there is nothing to admit a bed against."""
        v1 = json.loads(FIXTURE_V1.read_text(encoding="utf-8"))["valid"]
        with pytest.raises(ValidationError):
            AmbientChunkRequestV2.model_validate_json(
                json.dumps({**v1, "schema_version": "fluctara.ambient-chunk-request.v2"})
            )

    def test_the_v2_header_restates_v1_exactly(self) -> None:
        """Pin the one copy this contract makes.

        The v2 header restates v1's fields rather than inheriting them, because
        narrowing a version literal in a subclass is not a subtype relation and
        reordering v1 to share a base would rewrite a published schema. A restated
        copy can drift, so it is compared here field by field — annotation and
        constraints included — and only the version literal and the added level
        may differ.
        """
        v1_fields = AmbientChunkHeader.model_fields
        v2_fields = AmbientChunkHeaderV2.model_fields
        assert set(v2_fields) == set(v1_fields) | {"admitted_bed_gain_db"}
        for name, field in v1_fields.items():
            if name == "schema_version":
                continue
            assert repr(v2_fields[name]) == repr(field), name


class TestServerIssuedBedLevel:
    """The level is derived from the declaration, on every request, and returned."""

    def test_a_v1_request_still_produces_a_v1_header(self) -> None:
        """The older client is unaffected: no carrier declared, no level issued."""
        pytest.importorskip("fluctara_engine")
        v1 = json.loads(FIXTURE_V1.read_text(encoding="utf-8"))["valid"]
        packet = render_ambient_chunk(AmbientChunkRequest.model_validate({**v1, "frame_count": 1}))
        header = header_of(packet)
        assert header["schema_version"] == "fluctara.ambient-chunk.v1"
        assert "admitted_bed_gain_db" not in header

    def test_an_admitted_request_carries_the_level_it_asked_for(self) -> None:
        """A quiet bed under a quiet carrier passes through untouched."""
        pytest.importorskip("fluctara_engine")
        header = header_of(render_ambient_chunk(request(frame_count=1)))
        assert header["schema_version"] == "fluctara.ambient-chunk.v2"
        assert header["admitted_bed_gain_db"] == -18.0

    def test_the_carrier_and_level_never_reach_the_header(self) -> None:
        """The header describes the audio delivered, not the request that asked."""
        pytest.importorskip("fluctara_engine")
        header = header_of(render_ambient_chunk(request(frame_count=1)))
        assert "carrier" not in header
        assert "bed_gain_db" not in header

    def test_a_request_louder_than_its_carrier_allows_is_served_quieter(self) -> None:
        """Clamping, not refusal — and the header carries the number to apply."""
        pytest.importorskip("fluctara_engine")
        loud = request(frame_count=1, carrier=carrier(0.7), bed_gain_db=-1.0)
        header = header_of(render_ambient_chunk(loud))
        ceiling = max_admissible_bed_gain_db(loud.carrier)
        assert ceiling is not None
        assert header["admitted_bed_gain_db"] == ceiling
        assert header["admitted_bed_gain_db"] < -1.0

    def test_a_carrier_at_the_ceiling_is_refused_before_any_audio_is_rendered(self) -> None:
        """No headroom means no bytes; the refusal is the whole response."""
        with pytest.raises(AmbientChunkError) as raised:
            render_ambient_chunk(request(frame_count=1, carrier=carrier(0.95), bed_gain_db=-40.0))
        assert raised.value.status == 422
        assert raised.value.code == "ambient_bed_no_headroom"

    def test_a_carrier_with_no_probe_is_refused(self) -> None:
        """A bed under noise could not be qualified, whatever headroom is spare."""
        with pytest.raises(AmbientChunkError) as raised:
            render_ambient_chunk(request(frame_count=1, carrier=carrier(0.2, body_type="noise")))
        assert raised.value.code == "ambient_bed_scene_unqualifiable"

    def test_a_refusal_costs_nothing_but_the_check(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Admission runs before synthesis, so a refused request renders no audio."""

        def spy(*_: object, **__: object) -> None:
            """Fail loudly if synthesis is reached at all."""
            raise AssertionError("synthesis must not run for a refused bed")

        monkeypatch.setattr(ambient_chunks, "AudioSynthesizer", spy)
        with pytest.raises(AmbientChunkError):
            render_ambient_chunk(request(frame_count=1, carrier=carrier(0.95), bed_gain_db=-40.0))
