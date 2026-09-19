# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio portable content contract tests
"""Validate stored Studio settings through actual generation request models."""

import pytest
from pydantic import ValidationError

from fluctara.api.v1.audio_catalogue import generator_catalogue
from fluctara.contracts.studio_project import StudioSettings
from fluctara.studio.validation import normalize_studio_settings


@pytest.mark.parametrize(
    "generator", ["binaural", "isochronic", "noise", "chaos", "binaural/chaos", "isochronic/chaos"]
)
def test_effective_defaults_are_retained_from_real_generator_schema(generator: str) -> None:
    """A sparse draft becomes stable effective settings without rendering audio."""
    settings = StudioSettings.model_validate(
        {"generator": generator, "parameters": {"duration_s": 2.0}}
    )
    normalized = normalize_studio_settings(settings)
    schema = generator_catalogue()["generators"][generator]["properties"]
    expected = {
        name: value["default"] for name, value in schema.items() if value.get("default") is not None
    }
    expected["duration_s"] = 2.0
    assert normalized.parameters == expected
    assert settings.parameters == {"duration_s": 2.0}
    assert normalize_studio_settings(normalized) == normalized


@pytest.mark.parametrize(
    "parameters",
    [
        {"carrier_hz": 19},
        {"sample_rate": 1},
        {"bit_depth": 12},
        {"duration_s": "2"},
        {"duration_s": 2, "typo": 1},
    ],
)
def test_invalid_settings_cannot_be_saved_as_valid_generator_configuration(
    parameters: dict[str, object],
) -> None:
    """Unknown names and coerced or out-of-range values cannot silently change a project."""
    settings = StudioSettings.model_validate({"generator": "binaural", "parameters": parameters})
    with pytest.raises((ValueError, ValidationError)):
        normalize_studio_settings(settings)


def test_chaos_initial_state_survives_normalization_and_portable_round_trip() -> None:
    """Retain all three native coordinates rather than falling back to generator defaults."""
    from fluctara.contracts.studio_project import PortableStudioProject, StudioProjectContent

    settings = StudioSettings.model_validate(
        {"generator": "chaos", "parameters": {"duration_s": 0.1, "initial_state": [0.1, -2, 3.25]}}
    )
    normalized = normalize_studio_settings(settings)
    assert normalized.parameters["initial_state"] == (0.1, -2.0, 3.25)
    portable = PortableStudioProject.from_content(
        StudioProjectContent(title="Initial state", settings=normalized)
    )
    assert portable.content().settings.parameters == normalized.parameters


@pytest.mark.parametrize(
    "value", [[1, 2], [1, 2, 3, 4], [True, 2, 3], ["1", 2, 3], [float("inf"), 2, 3], [2**54, 2, 3]]
)
def test_chaos_initial_state_refuses_nonportable_coordinates(value: list[object]) -> None:
    """Malformed vectors cannot acquire a valid stored settings identity."""
    with pytest.raises(ValidationError):
        StudioSettings.model_validate(
            {"generator": "chaos", "parameters": {"initial_state": value}}
        )
