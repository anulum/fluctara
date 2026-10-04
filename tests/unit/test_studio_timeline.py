# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio timeline public contract qualification
"""Exercise supported frame compositions and hostile portable imports through public models."""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.contracts.studio_project import CreateStudioProject, ImportStudioProject
from fluctara.contracts.studio_timeline import (
    PortableStudioTimeline,
    StudioTimelineContent,
    timeline_content_json,
)

FIXTURE = Path(__file__).parents[1] / "fixtures/studio-timeline.json"


def document() -> dict[str, object]:
    """Read the shared, real two-scene frame-domain carrier fixture."""
    value: object = json.loads(FIXTURE.read_text())
    assert isinstance(value, dict)
    return value


def test_timeline_revision_and_portable_content_preserve_frames_and_rules() -> None:
    """The public create/import chain retains the exact canonical v2 content."""
    content = StudioTimelineContent.model_validate(document())
    portable = PortableStudioTimeline.from_content(content)
    assert portable.content() == content
    assert portable.content_json == timeline_content_json(content)
    request = CreateStudioProject(idempotency_key="timeline", content=content)
    restored = ImportStudioProject.model_validate_json(
        json.dumps({"idempotency_key": "import", "portable": portable.model_dump()})
    )
    assert restored.portable.content() == request.content
    assert hashlib.sha256(portable.content_json.encode()).hexdigest() == portable.sha256
    # Explicit incompatible envelope/content combinations cannot receive a digest blessing.
    for version in ("fluctara.studio-export.v1", "fluctara.studio-export.v9"):
        with pytest.raises(ValidationError):
            ImportStudioProject.model_validate(
                {
                    "idempotency_key": "bad",
                    "portable": {**portable.model_dump(), "schema_version": version},
                }
            )


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("pulse", [0.1, 1.6, 100.0])
def test_supported_custom_carriers_at_both_sample_rates(rate: int, pulse: float) -> None:
    """Renderer-supported pulse cases retain phase parameters independently of scene gain."""
    value = document()
    value["sample_rate_hz"] = rate
    scenes = value["scenes"]
    assert isinstance(scenes, list)
    scenes[0]["body"]["beat_hz"] = pulse
    scenes[1]["body"]["pulse_hz"] = pulse
    scenes[0]["muted"] = True
    scenes[1]["solo"] = True
    content = StudioTimelineContent.model_validate(value)
    assert content.scenes[0].muted and content.scenes[1].solo
    assert content.sample_rate_hz == rate


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "fluctara.studio-project.v3"),
        ("sample_rate_hz", 88200),
        ("master_volume", True),
        ("master_volume", float("nan")),
        ("loop", 1),
        ("title", "\nouter\n"),
        ("title", "\ud800"),
        ("title", " "),
        ("title", "line\nnext"),
        ("scenes", []),
        ("markers", [{"id": "note", "frame": 88201, "label": "outside"}]),
        ("ambient", {"source": "rain"}),
    ],
)
def test_unqualified_or_nonportable_compositions_are_refused(field: str, value: object) -> None:
    """Malformed or unqualified lanes cannot enter the independent carrier project."""
    with pytest.raises(ValidationError):
        StudioTimelineContent.model_validate({**document(), field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", "note"),
        ("duration_frames", True),
        ("duration_frames", 100.5),
        ("duration_frames", 48_000 * 6 * 3600),
        ("transition_frames", 0),
        ("transition_frames", 44101),
        ("transition_curve", "equal-power"),
        ("volume", [{"frame": 1, "value": 1.0, "rule": "step"}]),
        (
            "volume",
            [
                {"frame": 0, "value": 1.0, "rule": "step"},
                {"frame": 0, "value": 0.5, "rule": "linear"},
            ],
        ),
        (
            "volume",
            [
                {"frame": 0, "value": 1.0, "rule": "step"},
                {"frame": 44101, "value": 0.5, "rule": "linear"},
            ],
        ),
        ("volume", [{"frame": 0, "value": 1.1, "rule": "step"}]),
        ("volume", [{"frame": 0, "value": 1.0, "rule": "exponential"}]),
        ("body", {"type": "noise", "color": "violet", "amplitude": 0.25}),
        ("body", {"type": "solfeggio", "frequency_hz": 2000.1, "amplitude": 0.25}),
        ("body", {"type": "binaural", "carrier_hz": 220.0, "beat_hz": 0.01, "amplitude": 0.25}),
    ],
)
def test_scene_intervals_and_automation_cannot_escape_supported_rules(
    field: str, value: object
) -> None:
    """Reject unsafe ranges, duplicate identities and ambiguous automation schedules."""
    data = document()
    scenes = data["scenes"]
    assert isinstance(scenes, list)
    scenes[0][field] = value
    with pytest.raises(ValidationError):
        StudioTimelineContent.model_validate(data)


def test_portable_refuses_tampering_ambiguous_json_and_oversize_utf8() -> None:
    """A matching hash cannot bypass schema, duplicate-key, canonical or byte-budget checks."""
    content = StudioTimelineContent.model_validate(document())
    envelope = PortableStudioTimeline.from_content(content)
    with pytest.raises(ValidationError, match="digest"):
        PortableStudioTimeline(content_json=envelope.content_json + " ", sha256=envelope.sha256)
    for text in (
        json.dumps(document(), indent=2),
        envelope.content_json[:-1] + ',"title":"Carrier composition"}',
        envelope.content_json.replace("studio-project.v2", "studio-project.v8"),
    ):
        with pytest.raises(ValidationError):
            PortableStudioTimeline(
                content_json=text, sha256=hashlib.sha256(text.encode()).hexdigest()
            )
    value = document()
    scenes = value["scenes"]
    assert isinstance(scenes, list)
    value["scenes"] = [{**scenes[0], "id": f"scene-{i}", "label": "😀" * 160} for i in range(64)]
    value["markers"] = [{"id": f"note-{i}", "frame": 0, "label": "😀" * 160} for i in range(128)]
    large = StudioTimelineContent.model_validate(value)
    with pytest.raises(ValueError, match="byte budget"):
        PortableStudioTimeline.from_content(large)


def test_shared_noise_and_solfeggio_bodies_use_existing_player_bounds() -> None:
    """Accept the remaining renderer bodies, including the exact solfeggio upper boundary."""
    for body in (
        {"type": "solfeggio", "frequency_hz": 2000.0, "amplitude": 0.25},
        {"type": "noise", "color": "brown", "amplitude": 0.25},
    ):
        data = document()
        scenes = data["scenes"]
        assert isinstance(scenes, list)
        scenes[0]["body"] = body
        assert StudioTimelineContent.model_validate(data).scenes[0].body.type == body["type"]
    data = document()
    data["title"] = "\u0085Unicode title\u0085"
    assert StudioTimelineContent.model_validate(data).title == "Unicode title"
