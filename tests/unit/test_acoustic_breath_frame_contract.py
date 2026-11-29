# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical fluctara.frame.v1 contract tests for acoustic breath telemetry
"""Validate browser acoustic-breath frames against SignalFrame and JSON Schema v1."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError

from fluctara.contracts.frames import SignalFrame, parse_frame

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "fluctara.frame.v1.schema.json"


def _load_schema_validator() -> jsonschema.Draft202012Validator:
    """Load the published Draft 2020-12 validator for ``fluctara.frame.v1``."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


def _canonical_acoustic_breath_payload(
    *,
    valid: bool = True,
    authorization_refs: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Build the exact wire payload emitted by ``buildAcousticBreathSignalFrame``."""
    return {
        "schema": "fluctara.frame.v1",
        "frame_type": "signal",
        "frame_id": "browser:acoustic-breath:1",
        "stream_id": "browser:acoustic-breath",
        "source": {
            "source_id": "browser-microphone-acoustic-breath",
            "source_kind": "browser_acoustic_microphone",
            "manufacturer": "Browser",
            "model": "Acoustic Breath Worklet",
            "firmware": None,
            "hardware_id_hash": None,
            "simulated": False,
        },
        "time": {
            "schema": "fluctara.scientific-time.v1",
            "role": "host_receive",
            "origin": "host_observed",
            "domain_id": "browser-audiocontext",
            "epoch_id": "acoustic-1700000000000",
            "ticks": 2_000_000_000,
            "sequence": 1,
            "uncertainty_ns": 25_000_000,
        },
        "privacy_class": "health",
        "authorization_refs": authorization_refs if authorization_refs is not None else [],
        "quality": (
            [
                {
                    "code": "acoustic_breath_tier2_macro",
                    "severity": "information",
                    "channel_index": None,
                    "detail": "snr_db=11.4",
                }
            ]
            if valid
            else [
                {
                    "code": "acoustic_breath_input_clipped",
                    "severity": "invalid",
                    "channel_index": None,
                    "detail": "trust=tier3_observational",
                }
            ]
        ),
        "calibration_refs": [],
        "transformation_refs": [
            "airflow_bandpass_200_2400hz",
            "autocorrelation_quadrature_phase",
        ],
        "sampling_rate": {"numerator_hz": 20, "denominator": 1},
        "sample_count": 1,
        "layout": "channel_major",
        "channels": [
            {
                "index": 0,
                "channel_id": "breath_phase",
                "measure_id": "respiration.phase",
                "unit_ucum": "rad",
                "axes": [],
                "body_site": {
                    "site_id": "airway.ambient_airflow",
                    "laterality": None,
                    "placement": "browser_microphone",
                },
            },
            {
                "index": 1,
                "channel_id": "breath_rate",
                "measure_id": "respiration.rate",
                "unit_ucum": "/min",
                "axes": [],
                "body_site": {
                    "site_id": "airway.ambient_airflow",
                    "laterality": None,
                    "placement": "browser_microphone",
                },
            },
        ],
        "samples": {
            "encoding": "float64",
            "values": [1.25, 6.0] if valid else [0.0, 0.0],
        },
        "missing": [] if valid else [{"offset": 0, "length": 1, "reason": "input_clipped"}],
    }


def test_canonical_acoustic_breath_frames_validate_in_pydantic_and_json_schema() -> None:
    """Both Tier-2 locked and Tier-3 clipped payloads pass SignalFrame and Draft 2020-12."""
    validator = _load_schema_validator()

    locked = _canonical_acoustic_breath_payload(valid=True)
    validator.validate(locked)
    parsed_locked = parse_frame(locked)
    assert isinstance(parsed_locked, SignalFrame)
    assert parsed_locked.time.uncertainty_ns == 25_000_000
    assert parsed_locked.missing == []

    clipped = _canonical_acoustic_breath_payload(valid=False)
    validator.validate(clipped)
    parsed_clipped = SignalFrame.model_validate(clipped)
    assert len(parsed_clipped.missing) == 1
    assert parsed_clipped.missing[0].reason == "input_clipped"

    with_auth = _canonical_acoustic_breath_payload(
        valid=True,
        authorization_refs=[
            {
                "authority_id": "consent-local-01",
                "purpose_id": "macro_breath_pacing",
                "basis": "explicit_consent",
                "policy_version": "2026-11",
            }
        ],
    )
    validator.validate(with_auth)
    parsed_auth = SignalFrame.model_validate(with_auth)
    assert len(parsed_auth.authorization_refs) == 1
    assert parsed_auth.authorization_refs[0].authority_id == "consent-local-01"


def test_legacy_noncanonical_acoustic_breath_fields_are_rejected() -> None:
    """Confirm non-canonical time roles, extra fields, and bare string auth refs fail closed."""
    validator = _load_schema_validator()

    bad_time = _canonical_acoustic_breath_payload()
    bad_time["time"]["role"] = "acquisition_device"
    bad_time["time"]["origin"] = "host_monotonic"
    bad_time["time"]["tick_rate_hz"] = 1_000_000
    with pytest.raises(ValidationError):
        SignalFrame.model_validate(bad_time)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(bad_time)

    bad_channel = _canonical_acoustic_breath_payload()
    bad_channel["channels"][0]["reference"] = "acoustic_airflow"
    with pytest.raises(ValidationError):
        SignalFrame.model_validate(bad_channel)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(bad_channel)

    bad_auth = _canonical_acoustic_breath_payload()
    bad_auth["authorization_refs"] = ["consent-bare-string"]
    with pytest.raises(ValidationError):
        SignalFrame.model_validate(bad_auth)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(bad_auth)
