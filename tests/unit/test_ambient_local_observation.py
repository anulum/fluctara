# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded-interval observation contract
"""Refuse an observation that claims more than its own interval allows."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.audio.ambient_local_probe import NativeProbeUnavailableError, observe_interval
from fluctara.contracts.ambient_local_observation import (
    LocalObservationReport,
    LocalProbeObservation,
    ObservationInterval,
)

LOCAL = {
    "peak_abs_carrier": 0.3,
    "peak_abs_reconstructed": 0.3,
    "max_sample_step_carrier": 0.04,
    "max_sample_step_reconstructed": 0.04,
    "excess_step": 0.0,
}

SPECTRAL = {
    "probe_id": "alpha",
    "passed": True,
    "reconstruction_max_abs_error": 1e-9,
    "spectral_margin_db": 60.0,
    "required_spectral_margin_db": 6.0,
}


def observation(**overrides: Any) -> LocalProbeObservation:
    """Build a long-enough observation that carries its spectral evidence."""
    fields: dict[str, Any] = {
        "probe_id": "alpha",
        "label": "steady",
        "start_frame": 24_000,
        "frame_count": 48_000,
        "reconstruction_max_abs_error": 1e-9,
        "cycle_hz": 10.0,
        "required_frames": 48_000,
        "local": LOCAL,
        "spectral": SPECTRAL,
    }
    fields.update(overrides)
    return LocalProbeObservation(**fields)


class TestInterval:
    """The interval names where evidence looked."""

    def test_a_named_interval_is_accepted(self) -> None:
        """The ordinary case stands."""
        assert ObservationInterval(label="transition", start_frame=0, frame_count=4_800).label

    @pytest.mark.parametrize("label", ["", "has space", "sl/ash"])
    def test_a_label_must_be_usable_as_an_identifier(self, label: str) -> None:
        """Evidence is filed under this name; it may not contain surprises."""
        with pytest.raises(ValidationError):
            ObservationInterval(label=label, start_frame=0, frame_count=10)

    def test_an_empty_interval_is_refused(self) -> None:
        """There is nothing to observe in no frames."""
        with pytest.raises(ValidationError):
            ObservationInterval(label="empty", start_frame=0, frame_count=0)

    def test_an_interval_beyond_the_safe_frame_range_is_refused(self) -> None:
        """Frame arithmetic must stay exact in a double."""
        with pytest.raises(ValidationError, match="safe frame range"):
            ObservationInterval(label="far", start_frame=2**53 - 2, frame_count=10)


class TestObservation:
    """The contract exists to stop a short interval claiming a spectrum."""

    def test_a_long_enough_interval_carries_its_spectral_evidence(self) -> None:
        """The earned case is accepted and says so."""
        assert observation().carries_spectral_evidence is True

    def test_a_short_interval_withholds_it_but_still_measures(self) -> None:
        """The refusal is the normal outcome around a transition.

        What matters is that the refused interval is not left silent: the
        sample-wise error and the exact local checks need no cycles and are
        carried regardless.
        """
        withheld = observation(label="transition", frame_count=4_800, spectral=None)
        assert withheld.carries_spectral_evidence is False
        assert withheld.reconstruction_max_abs_error == 1e-9
        assert withheld.local.peak_abs_carrier == 0.3
        assert withheld.local.excess_step == 0.0

    def test_a_reconstruction_that_adds_a_discontinuity_is_visible_locally(self) -> None:
        """A click at a crossfade is a step the reference does not have."""
        clicked = observation(
            label="clicked",
            frame_count=4_800,
            spectral=None,
            local={**LOCAL, "max_sample_step_reconstructed": 0.9, "excess_step": 0.86},
        )
        assert clicked.local.excess_step > 0.5

    def test_a_spectral_claim_on_too_short_an_interval_is_refused(self) -> None:
        """This is the fabrication the whole contract exists to prevent.

        The native side will not produce it, and writing the JSON by hand must
        not be a way around that.
        """
        with pytest.raises(ValidationError, match="shorter than it requires"):
            observation(frame_count=4_800)

    def test_a_missing_spectral_claim_on_a_long_interval_is_refused(self) -> None:
        """Silence about an interval that could have been observed is also wrong."""
        with pytest.raises(ValidationError, match="missing from an interval long enough"):
            observation(spectral=None)

    def test_an_observation_without_a_cycle_is_accepted(self) -> None:
        """A generic probe depends on no cycle and still resolves a band."""
        assert observation(cycle_hz=None).cycle_hz is None

    def test_the_native_verdict_is_carried_verbatim_including_new_fields(self) -> None:
        """A newer engine must stay readable rather than become unfamiliar."""
        richer = observation(spectral={**SPECTRAL, "some_future_measurement": 1.25})
        assert richer.spectral is not None
        assert richer.spectral.passed is True


def test_an_absent_engine_is_reported_as_absent_not_as_an_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A synthetic observation would be indistinguishable from a real one."""
    monkeypatch.setitem(sys.modules, "fluctara_engine", None)
    with pytest.raises(NativeProbeUnavailableError):
        observe_interval(
            {"probe_id": "alpha"},
            [[0.0], [0.0]],
            [[0.0], [0.0]],
            [[0.0], [0.0]],
            48_000,
            ObservationInterval(label="any", start_frame=0, frame_count=1),
        )


class TestReport:
    """The envelope says which run the intervals came from."""

    def report(self, **overrides: Any) -> LocalObservationReport:
        """Build a report holding one earned observation."""
        fields: dict[str, Any] = {
            "schema_version": "fluctara.ambient-local-observations.v1",
            "sample_rate_hz": 48_000,
            "frames": 96_000,
            "bed_present": True,
            "observations": (observation(),),
        }
        fields.update(overrides)
        return LocalObservationReport(**fields)

    def test_a_coherent_report_is_accepted(self) -> None:
        """The ordinary case stands."""
        assert self.report().frames == 96_000

    def test_an_interval_leaving_the_run_is_refused(self) -> None:
        """An interval cannot describe frames the run never captured."""
        with pytest.raises(ValidationError, match="leaves the 48000 captured frames"):
            self.report(frames=48_000, observations=(observation(start_frame=24_000),))

    def test_a_duplicate_label_is_refused(self) -> None:
        """Two intervals under one name make the evidence unreadable."""
        with pytest.raises(ValidationError, match="duplicate observation label"):
            self.report(observations=(observation(), observation()))

    def test_an_unsupported_rate_is_refused(self) -> None:
        """Only the two rates the engine and the route both support."""
        with pytest.raises(ValidationError, match="unsupported observation sample rate"):
            self.report(sample_rate_hz=96_000)

    def test_the_published_schema_matches_the_runtime_model(self) -> None:
        """A model change without regenerating the schema must fail here."""
        schema_path = (
            Path(__file__).parents[2] / "schemas/fluctara.ambient-local-observations.v1.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        importlib.import_module("jsonschema").Draft202012Validator.check_schema(schema)
        assert {key: value for key, value in schema.items() if key != "$schema"} == (
            LocalObservationReport.model_json_schema()
        )

    def test_the_published_schema_is_a_shape_contract_only(self) -> None:
        """The semantic checks are invisible to JSON Schema, and that is stated.

        An interval leaving the run is refused by the model and accepted by the
        schema, so a consumer validating only against the schema has not checked
        the thing this contract exists for.
        """
        schema_path = (
            Path(__file__).parents[2] / "schemas/fluctara.ambient-local-observations.v1.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = importlib.import_module("jsonschema").Draft202012Validator(schema)
        overrunning = {
            "schema_version": "fluctara.ambient-local-observations.v1",
            "sample_rate_hz": 48_000,
            "frames": 48_000,
            "bed_present": False,
            "observations": [json.loads(observation(start_frame=24_000).model_dump_json())],
        }
        assert validator.is_valid(overrunning)
        with pytest.raises(ValidationError, match="leaves the"):
            LocalObservationReport.model_validate(overrunning)
