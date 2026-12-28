# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Official BIDS validator discovery and execution
"""Exercise the process boundary, including installations without the optional CLI."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from fluctara.research import (
    BidsExportPolicy,
    BidsValidatorTimeouts,
    export_bids_eeg_dataset,
    run_official_bids_validator,
    validate_bids_eeg_dataset,
    validate_bids_multimodal_dataset,
)
from tests.bids_support import sample_recording
from tests.device_python import run_device_python


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    """Export one complete recording and check its validation result."""
    recording = sample_recording("official-subj-1")
    root = tmp_path / "bids_official"
    manifest = export_bids_eeg_dataset(
        [recording],
        root,
        policy=BidsExportPolicy(study_name="Official Validator Study"),
        consent_checker={recording.participant_id}.__contains__,
        telemetry_format="jsonl",
    )
    assert manifest.validation.valid
    return root


@pytest.mark.parametrize(
    "limits",
    [
        pytest.param(BidsValidatorTimeouts(version_s=0), id="version"),
        pytest.param(BidsValidatorTimeouts(validation_s=0), id="validation"),
    ],
)
def test_a_validator_that_times_out_is_a_run_with_an_error(
    tmp_path: Path, limits: BidsValidatorTimeouts
) -> None:
    """Expire the selected command immediately, without relying on process speed."""
    ran, errors, version = run_official_bids_validator(
        tmp_path, validator_bin=sys.executable, timeouts=limits
    )
    assert ran
    assert errors == ("Official bids-validator timed out after 0 s.",)
    assert version is None


def test_a_required_validator_that_times_out_fails_the_dataset(dataset: Path) -> None:
    """The multimodal entry point passes its time limits through to the EEG check."""
    report = validate_bids_multimodal_dataset(
        dataset,
        require_official_validator=True,
        official_validator_bin=sys.executable,
        official_validator_timeouts=BidsValidatorTimeouts(validation_s=0),
    )
    assert not report.valid
    assert report.official_validator_ran
    assert report.errors == ("Official bids-validator timed out after 0 s.",)


def test_a_validator_that_cannot_start_its_main_run_is_a_run_with_an_error() -> None:
    """A NUL in the dataset path prevents the second command from starting."""
    ran, errors, version = run_official_bids_validator(
        Path("invalid\0dataset"), validator_bin=sys.executable
    )
    assert ran
    assert version is None
    assert len(errors) == 1
    assert errors[0].startswith("Official bids-validator failed to execute:")


def test_command_failure_does_not_hide_missing_dataset_files(tmp_path: Path) -> None:
    """Keep local findings when the official command cannot check an empty dataset."""
    report = validate_bids_eeg_dataset(
        tmp_path, require_official_validator=True, official_validator_bin=sys.executable
    )
    assert not report.valid
    assert report.official_validator_ran
    assert "Missing required top-level dataset_description.json." in report.errors
    assert "Missing required top-level participants.tsv." in report.errors
    assert any("no BIDS-EEG" in error for error in report.errors)
    assert any("Official bids-validator failed" in error for error in report.errors)


def test_a_wrong_executable_reports_its_version_and_fails_validation(dataset: Path) -> None:
    """Python accepts --version and rejects --json, so no report is available."""
    report = validate_bids_eeg_dataset(dataset, official_validator_bin=sys.executable)
    assert not report.valid
    assert report.official_validator_ran
    assert report.official_validator_version is not None
    assert report.official_validator_version.startswith("Python ")
    assert report.errors == (
        "Official bids-validator failed (rc=2): "
        "Official bids-validator did not emit a parseable JSON report.",
    )


@pytest.mark.parametrize("requirement", ["", "yes"], ids=["optional", "required"])
def test_an_installation_without_the_validator(
    dataset: Path, tmp_path: Path, requirement: str
) -> None:
    """Run with an empty executable search path and the chosen deployment policy."""
    run_device_python(
        __file__,
        str(dataset),
        pythonpath=os.pathsep.join(sys.path),
        PATH=str(tmp_path),
        FLUCTARA_BIDS_VALIDATOR_BIN="",
        FLUCTARA_BIDS_REQUIRE_OFFICIAL_VALIDATOR=requirement,
    )


def test_official_bids_validator_hook_and_fail_closed_requirement(dataset: Path) -> None:
    """Reject a missing executable and compare valid and damaged data when installed."""
    missing = dataset.parent / "missing-validator"
    ran, errors, version = run_official_bids_validator(dataset, validator_bin=str(missing))
    assert ran
    assert version is None
    assert len(errors) == 1
    assert "failed to execute" in errors[0]
    assert missing.name in errors[0]

    configured = os.environ.get("FLUCTARA_BIDS_VALIDATOR_BIN") or shutil.which("bids-validator")
    if configured:
        report = validate_bids_eeg_dataset(
            dataset, require_official_validator=True, official_validator_bin=configured
        )
        assert report.valid and report.official_validator_ran
        assert report.official_validator_version
        assert report.errors == ()

        sidecar = next(dataset.rglob("*_eeg.json"))
        fields = json.loads(sidecar.read_text(encoding="utf-8"))
        del fields["SoftwareFilters"]
        sidecar.write_text(json.dumps(fields), encoding="utf-8")
        invalid = validate_bids_eeg_dataset(dataset, require_official_validator=True)
        assert not invalid.valid and invalid.official_validator_ran
        assert invalid.official_validator_version == report.official_validator_version
        assert any("SoftwareFilters" in error for error in invalid.errors)
        assert any(error.startswith("Official bids-validator [") for error in invalid.errors)


@pytest.mark.parametrize("limit", [-1.0, float("inf"), float("nan")])
def test_invalid_limits_are_rejected_before_launch(limit: float) -> None:
    """Reject a bad limit for either command before starting any process."""
    with pytest.raises(ValueError, match="finite and nonnegative"):
        BidsValidatorTimeouts(version_s=limit)
    with pytest.raises(ValueError, match="finite and nonnegative"):
        BidsValidatorTimeouts(validation_s=limit)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    assert shutil.which("bids-validator") is None
    default = validate_bids_eeg_dataset(root)
    required = validate_bids_eeg_dataset(root, require_official_validator=True)
    assert not required.valid
    assert not required.official_validator_ran
    assert any("Official bids-validator is required" in err for err in required.errors)
    if os.environ["FLUCTARA_BIDS_REQUIRE_OFFICIAL_VALIDATOR"] == "yes":
        assert not default.valid
        assert default.errors == required.errors
    else:
        assert default.valid and not default.official_validator_ran
