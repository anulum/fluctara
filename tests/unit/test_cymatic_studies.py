# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic still-study admission
"""Version, allocation, exact sampling and discriminator admission contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fluctara.cymatics.studies import ImageRequest


@pytest.mark.parametrize(
    "study",
    [
        {"kind": "chladni", "m": True},
        {"kind": "chladni", "n": 21},
        {"kind": "chladni", "resolution": 257},
        {"kind": "chladni", "frequency": float("nan")},
        {"kind": "faraday", "amplitude": -0.1},
        {"kind": "faraday", "viscosity": float("inf")},
        {"kind": "lissajous", "freq_x": 0.0},
        {"kind": "lissajous", "n_points": 4097},
        {"kind": "oscilloscope", "frequencies": [4.0], "sample_rate": 8},
        {"kind": "oscilloscope", "frequencies": [1.0], "amplitudes": [1.0, 0.1]},
        {"kind": "oscilloscope", "frequencies": [0.0], "duration_ms": 0.01, "sample_rate": 8},
        {"kind": "spectrum"},
        {"kind": "spectrum", "signal": [0.0]},
        {"kind": "spectrum", "signal": [33.0, 0.0]},
        {"kind": "spectrum", "signal": [0.0, 0.0], "frequencies": [1.0]},
        {"kind": "scpn", "layer": True},
        {"kind": "scpn", "layer": 17},
        {"kind": "scpn", "layer": 1, "phase": float("nan")},
        {"kind": "sand"},
        {"kind": "3d"},
        {},
    ],
)
def test_invalid_study_never_admits_generation(study: dict[str, object]) -> None:
    """Whole-study admission inherits each numerical owner's real resource boundaries."""
    with pytest.raises(ValidationError):
        ImageRequest.model_validate(
            {"schema_version": "fluctara.cymatics-image.v1", "study": study}
        )


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "fluctara.cymatics-image.v0"},
        {"width": True},
        {"width": 7},
        {"height": 1025},
        {"width": "512"},
        {"colour_scheme": "unrecognised"},
        {"color_scheme": "classic"},
        {"account_id": "other"},
    ],
)
def test_image_control_refusals_are_explicit(change: dict[str, object]) -> None:
    """Unknown versions, styles, coercions, account selectors and allocations are refused."""
    with pytest.raises(ValidationError):
        ImageRequest.model_validate(
            {"schema_version": "fluctara.cymatics-image.v1", "study": {"kind": "chladni"}, **change}
        )


def test_image_version_is_required_and_phase_alias_is_normalised() -> None:
    """No implicit wire-version fallback; existing phase alias retains radians exactly."""
    with pytest.raises(ValidationError):
        ImageRequest.model_validate({"study": {"kind": "chladni"}})
    request = ImageRequest.model_validate(
        {
            "schema_version": "fluctara.cymatics-image.v1",
            "study": {"kind": "lissajous", "phase_offset": 1.25},
        }
    )
    assert request.study.model_dump()["phase"] == 1.25


@pytest.mark.parametrize(
    "study",
    [
        {"kind": "chladni", "m": 1, "n": 20, "resolution": 8, "frequency": 20000.0},
        {
            "kind": "faraday",
            "resolution": 256,
            "frequency": 0.0,
            "amplitude": 0.0,
            "viscosity": 100.0,
        },
        {"kind": "lissajous", "freq_x": 20000.0, "freq_y": 1.0, "phase": -1000000.0, "n_points": 2},
        {"kind": "oscilloscope", "frequencies": [0.0], "sample_rate": 2, "duration_ms": 1000.0},
        {"kind": "spectrum", "signal": [-32.0, 32.0], "sample_rate": 192000},
        {"kind": "scpn", "layer": 16, "resolution": 8, "phase": 1000000.0},
    ],
)
def test_supported_studies_round_trip_exact_controls(study: dict[str, object]) -> None:
    """Each supported discriminator remains reconstructible without changing accepted values."""
    request = ImageRequest.model_validate(
        {"schema_version": "fluctara.cymatics-image.v1", "study": study, "width": 8, "height": 1024}
    )
    replay = ImageRequest.model_validate_json(request.model_dump_json())
    assert replay == request
