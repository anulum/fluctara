# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio portable content contract tests
"""Exercise public persisted/imported project schemas and exact portable integrity."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    PortableStudioProject,
    ReviseStudioProject,
    StudioProjectContent,
    StudioSettings,
)


def test_portable_unicode_and_numeric_settings_round_trip_without_account_identity() -> None:
    """Export preserves exact numeric text and Unicode while revision metadata stays separate."""
    content = StudioProjectContent(
        title="  Štúdio — skúška  ",
        settings=StudioSettings(
            generator="noise", parameters={"amplitude": 1e-7, "sample_rate": 48000, "color": "pink"}
        ),
    )
    envelope = PortableStudioProject.from_content(content)
    restored = PortableStudioProject.model_validate_json(envelope.model_dump_json())
    assert restored.content() == content
    assert restored.content().title == "Štúdio — skúška"
    assert restored.sha256 == hashlib.sha256(restored.content_json.encode()).hexdigest()
    created = CreateStudioProject(idempotency_key="create:one", content=restored.content())
    revised = ReviseStudioProject(**created.model_dump(), expected_revision=1)
    assert revised.content == content
    with pytest.raises(ValidationError):
        CreateStudioProject.model_validate({**created.model_dump(), "owner_id": "other-account"})
    with pytest.raises(ValidationError):
        ReviseStudioProject(**created.model_dump(), expected_revision=True)


@pytest.mark.parametrize(
    "parameters",
    [
        {"gain": float("nan")},
        {"gain": float("inf")},
        {"seed": 10**500},
        {"phase_offset": 1e20},
        {"phase_offset": -1e20},
        {"initial_state": [0.0, 9007199254740992.0, 1.0]},
        {"gain": [0.0, 1.0, 2.0]},
        {"gain": True},
        {"color": "\ud800"},
        {"\ud800": 1},
        {"": 1},
        {"x" * 129: 1},
        {"color": "x" * 257},
        {},
    ],
)
def test_nonportable_parameter_values_are_refused(parameters: dict[str, object]) -> None:
    """Reject malformed content before it can enter a portable project or persistence."""
    with pytest.raises(ValidationError):
        StudioSettings.model_validate({"generator": "noise", "parameters": parameters})


@pytest.mark.parametrize("title", [" ", "noise\x00project", "x" * 161, "\ud800"])
def test_invalid_titles_are_not_stored(title: str) -> None:
    """A title must remain usable as visible UI text."""
    with pytest.raises(ValidationError):
        StudioProjectContent(
            title=title, settings=StudioSettings(generator="noise", parameters={"color": "pink"})
        )


def test_import_refuses_tampering_noncanonical_and_unknown_schema() -> None:
    """Hash matching alone cannot bless altered shape, unsupported version or ambiguous JSON."""
    content = StudioProjectContent(
        title="Noise", settings=StudioSettings(generator="noise", parameters={"color": "pink"})
    )
    envelope = PortableStudioProject.from_content(content)
    with pytest.raises(ValidationError, match="digest"):
        PortableStudioProject(content_json=envelope.content_json + " ", sha256=envelope.sha256)
    for text in [
        json.dumps(json.loads(envelope.content_json), indent=2),
        envelope.content_json.replace("studio-project.v1", "studio-project.v0"),
        envelope.content_json[:-1] + ',"title":"Noise"}',
    ]:
        with pytest.raises(ValidationError):
            PortableStudioProject(
                content_json=text, sha256=hashlib.sha256(text.encode()).hexdigest()
            )
