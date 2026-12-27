# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-NIRS v1.9.0 Export and Entity-Rule Unit Tests
"""Unit tests for BIDS-NIRS v1.9.0 export, probe-scoped entity rules, and validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from fluctara.devices.optical import SnirfMeasurementChannel, SnirfRecording, SnirfStimulus
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
    BidsEventRecord,
    BidsExportPolicy,
    BidsValidationError,
    ExportPrivacyClassification,
    ResearchConsentError,
)
from fluctara.research.bids_nirs import (
    BidsNirsRecording,
    export_bids_nirs_dataset,
    validate_bids_nirs_dataset,
)
from fluctara.research.bids_nirs_validation import _entities_follow_order, _parse_entities
from tests.device_driver_installation import absent_package_folder, check_installation

_DATASET = "bids_nirs_out"


def _sample_snirf(
    *,
    subject_id: str = "raw-subject-1",
    length_unit: str = "mm",
    detector_x: float = 30.0,
    extra_tags: dict[str, str] | None = None,
) -> SnirfRecording:
    tags = {
        "SubjectID": subject_id,
        "MeasurementDate": "2026-12-06",
        "MeasurementTime": "12:00:00Z",
        "LengthUnit": length_unit,
        "TimeUnit": "s",
        "FrequencyUnit": "Hz",
    }
    if extra_tags:
        tags.update(extra_tags)
    return SnirfRecording(
        metadata_tags=tags,
        wavelengths_nm=(760.0, 850.0),
        source_pos_3d=((0.0, 0.0, 0.0),),
        detector_pos_3d=((detector_x, 0.0, 0.0), (8.0, 0.0, 0.0)),
        source_labels=("S1",),
        detector_labels=("D1", "D2"),
        time_s=(0.0, 0.1, 0.2, 0.3),
        data_time_series=(
            (1.0, 1.0, 1.0, 1.0),
            (0.98, 0.99, 0.995, 0.996),
            (0.95, 0.97, 0.99, 0.992),
            (0.97, 0.98, 0.993, 0.995),
        ),
        measurement_list=(
            SnirfMeasurementChannel(source_index=1, detector_index=1, wavelength_index=1),
            SnirfMeasurementChannel(source_index=1, detector_index=1, wavelength_index=2),
            SnirfMeasurementChannel(source_index=1, detector_index=2, wavelength_index=1),
            SnirfMeasurementChannel(source_index=1, detector_index=2, wavelength_index=2),
        ),
        stimuli=(SnirfStimulus(name="task_block", data=((1.0, 10.0, 1.0),)),),
    )


def _sample_bids_nirs(
    participant_id: str = "subj-opt-1",
    *,
    session_label: str | None = "01",
    acquisition_label: str | None = None,
    run_label: str | None = "01",
    coordinate_system: str = "Other",
    coordinate_units: str = "mm",
    coordinate_system_description: str | None = None,
    detector_x: float = 30.0,
    extra_tags: dict[str, str] | None = None,
    extra_sidecar_metadata: dict[str, Any] | None = None,
) -> BidsNirsRecording:
    return BidsNirsRecording(
        participant_id=participant_id,
        task_name="attention",
        sampling_frequency_hz=10.0,
        snirf=_sample_snirf(
            subject_id=participant_id,
            length_unit=coordinate_units,
            detector_x=detector_x,
            extra_tags=extra_tags,
        ),
        session_label=session_label,
        acquisition_label=acquisition_label,
        run_label=run_label,
        events=(BidsEventRecord(0.1, 0.2, "stimulus_onset", "cue"),),
        coordinate_system=coordinate_system,
        coordinate_units=coordinate_units,
        coordinate_system_description=coordinate_system_description,
        extra_sidecar_metadata=extra_sidecar_metadata or {},
    )


def test_bids_nirs_recording_constructor_and_entity_order_helpers() -> None:
    """Constructor validates BIDS labels, case-sensitive coordinate_units, and LengthUnit match."""
    snirf = _sample_snirf()
    with pytest.raises(ValueError, match="participant_id"):
        BidsNirsRecording(" ", "task1", 10.0, snirf)
    with pytest.raises(ValueError, match="task_name"):
        BidsNirsRecording("p1", "bad-task", 10.0, snirf)
    with pytest.raises(ValueError, match="session_label"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, session_label="bad-ses")
    with pytest.raises(ValueError, match="acquisition_label"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, acquisition_label="bad-acq")
    with pytest.raises(ValueError, match="run_label"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, run_label="bad-run")
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        BidsNirsRecording("p1", "task1", 0.0, snirf)
    with pytest.raises(ValueError, match="coordinate_system"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, coordinate_system=" ")
    with pytest.raises(ValueError, match="coordinate_units"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, coordinate_units="MM")
    with pytest.raises(ValueError, match="does not match"):
        BidsNirsRecording("p1", "task1", 10.0, snirf, coordinate_units="cm")

    assert _parse_entities("sub-01_ses-01") == [("sub", "01"), ("ses", "01")]
    assert _parse_entities("sub-01_badtoken") is None
    assert _entities_follow_order([("sub", "01"), ("ses", "01")], ("sub", "ses", "acq")) is True
    assert _entities_follow_order([], ("sub", "ses")) is False
    assert _entities_follow_order([("ses", "01")], ("sub", "ses")) is False
    assert _entities_follow_order([("sub", "01"), ("task", "t")], ("sub", "ses", "acq")) is False
    assert (
        _entities_follow_order([("sub", "01"), ("acq", "a"), ("ses", "01")], ("sub", "ses", "acq"))
        is False
    )


def test_bids_nirs_export_validation_consent_replacement_and_pii(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BIDS-NIRS export emits probe-scoped optodes/coordsystem and fails closed on mutations."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    consented_id = "alice.opt@example.org"
    withdrawn_id = "bob.opt@example.org"
    out_dir = tmp_path / _DATASET

    manifest = export_bids_nirs_dataset(
        [
            _sample_bids_nirs(
                consented_id,
                session_label="01",
                acquisition_label="frontal",
                run_label="01",
                coordinate_system_description="Frontal cap frame.",
                extra_sidecar_metadata={"CapSize": "56cm"},
            ),
            # Second run sharing exact same (sub, ses, acq) reuses optodes & coordsystem cleanly
            _sample_bids_nirs(
                consented_id,
                session_label="01",
                acquisition_label="frontal",
                run_label="02",
                coordinate_system_description="Frontal cap frame.",
            ),
            # Sessionless recording with standard coordinate system
            _sample_bids_nirs(
                consented_id,
                session_label=None,
                run_label=None,
                coordinate_system="CapTrak",
            ),
            _sample_bids_nirs(withdrawn_id),
        ],
        out_dir,
        policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
        consent_checker=lambda pid: pid == consented_id,
        participant_ages={consented_id: "29"},
    )
    assert manifest.bids_version == BIDS_SPEC_VERSION
    assert manifest.validation.valid is True
    # Inspect the same known-good files before introducing any validation faults.
    check_installation(tmp_path, "absent", __file__, driver="h5py")
    assert validate_bids_nirs_dataset(out_dir).valid
    assert manifest.excluded_without_consent == 1
    assert len(manifest.exported_subjects) == 1
    assert manifest.telemetry_format == "snirf"
    assert manifest.telemetry_path.endswith("_nirs.snirf")

    # Verify probe-scoped optodes.tsv and coordsystem.json contain NO task- or run- entities
    optode_files = sorted(p.name for p in out_dir.glob("sub-*/**/nirs/*_optodes.tsv"))
    coord_files = sorted(p.name for p in out_dir.glob("sub-*/**/nirs/*_coordsystem.json"))
    assert len(optode_files) == 2
    assert len(coord_files) == 2
    assert all("_task-" not in name and "_run-" not in name for name in optode_files)
    assert all("_run-" not in name for name in coord_files)
    p_json = json.loads((out_dir / "participants.json").read_text(encoding="utf-8"))
    assert "age" in p_json

    # Conflicting optode geometry in the same (sub, ses, acq) scope is refused
    with pytest.raises(ValueError, match="Conflicting probe geometry"):
        export_bids_nirs_dataset(
            [
                _sample_bids_nirs(consented_id, run_label="01", detector_x=30.0),
                _sample_bids_nirs(consented_id, run_label="02", detector_x=35.0),
            ],
            tmp_path / "conflict_geom",
            policy=BidsExportPolicy(study_name="Conflict Study"),
            consent_checker=lambda _pid: True,
        )

    # Replacement of existing BIDS-NIRS directory succeeds when allow_replace=True
    m2 = export_bids_nirs_dataset(
        [_sample_bids_nirs(consented_id)],
        out_dir,
        policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
        consent_checker=lambda pid: pid == consented_id,
        allow_replace=True,
    )
    assert m2.validation.valid is True

    # Destination refusal paths
    with pytest.raises(FileExistsError, match="already exists"):
        export_bids_nirs_dataset(
            [_sample_bids_nirs(consented_id)],
            out_dir,
            policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
            consent_checker=lambda _pid: True,
            allow_replace=False,
        )
    file_target = tmp_path / "a_file"
    file_target.write_text("x", encoding="utf-8")
    with pytest.raises(FileExistsError, match="not a directory"):
        export_bids_nirs_dataset(
            [_sample_bids_nirs(consented_id)],
            file_target,
            policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
            consent_checker=lambda _pid: True,
        )
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    assert (
        export_bids_nirs_dataset(
            [_sample_bids_nirs(consented_id)],
            empty_dir,
            policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
            consent_checker=lambda _pid: True,
        ).validation.valid
        is True
    )
    non_bids = tmp_path / "non_bids"
    non_bids.mkdir()
    (non_bids / "notes.txt").write_text("hello", encoding="utf-8")
    with pytest.raises(FileExistsError, match="non-BIDS"):
        export_bids_nirs_dataset(
            [_sample_bids_nirs(consented_id)],
            non_bids,
            policy=BidsExportPolicy(study_name="Optical fNIRS Study"),
            consent_checker=lambda _pid: True,
        )

    # Classification mismatch, zero consent, subject collision, and SNIRF metadata PII leak
    with pytest.raises(ValueError, match="contradicts"):
        export_bids_nirs_dataset(
            [_sample_bids_nirs("p1")],
            tmp_path / "bad_class",
            policy=BidsExportPolicy(study_name="Bad Class"),
            consent_checker=lambda _pid: True,
            pseudonymise_subjects=False,
        )
    with pytest.raises(ResearchConsentError):
        export_bids_nirs_dataset(
            [_sample_bids_nirs("p1")],
            tmp_path / "no_consent",
            policy=BidsExportPolicy(study_name="No Consent"),
            consent_checker=lambda _pid: False,
        )
    with pytest.raises(ValueError, match="refusing to merge"):
        export_bids_nirs_dataset(
            [_sample_bids_nirs("sub_01"), _sample_bids_nirs("sub-01")],
            tmp_path / "collide",
            policy=BidsExportPolicy(
                study_name="Collide",
                classification=ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED,
            ),
            consent_checker=lambda _pid: True,
            pseudonymise_subjects=False,
        )

    blocked_dir = tmp_path / "blocked_snirf_pii"
    with pytest.raises(BidsValidationError):
        export_bids_nirs_dataset(
            [
                _sample_bids_nirs(
                    "subj-clean",
                    extra_tags={"OperatorNote": "call +41 79 123 45 67"},
                )
            ],
            blocked_dir,
            policy=BidsExportPolicy(study_name="Blocked"),
            consent_checker=lambda _pid: True,
        )
    assert not blocked_dir.exists()

    # Validator edge cases
    assert validate_bids_nirs_dataset(tmp_path / "does_not_exist").valid is False
    bare = tmp_path / "bare"
    bare.mkdir()
    bare_report = validate_bids_nirs_dataset(bare)
    assert any("dataset_description.json" in e for e in bare_report.errors)
    assert any("participants.tsv" in e for e in bare_report.errors)
    assert any("*_nirs.json" in e for e in bare_report.errors)

    (bare / "dataset_description.json").write_text("{bad", encoding="utf-8")
    (bare / "participants.tsv").write_text("bad_col\nx\n", encoding="utf-8")
    r_bad_top = validate_bids_nirs_dataset(bare)
    assert any("not valid JSON" in e for e in r_bad_top.errors)
    assert any("participant_id" in e for e in r_bad_top.errors)

    (bare / "dataset_description.json").write_text("[]", encoding="utf-8")
    (bare / "participants.tsv").write_text("participant_id\nbad-label\n", encoding="utf-8")
    r_nondict = validate_bids_nirs_dataset(bare)
    assert any("JSON object" in e for e in r_nondict.errors)
    assert any("Invalid BIDS subject label" in e for e in r_nondict.errors)

    (bare / "dataset_description.json").write_text(
        json.dumps({"BIDSVersion": "1.0.0", "Name": ""}), encoding="utf-8"
    )
    r_ver = validate_bids_nirs_dataset(bare)
    assert any("BIDSVersion" in e for e in r_ver.errors)
    assert any("'Name'" in e for e in r_ver.errors)

    # Mutate files inside valid out_dir to hit every NIRS sidecar/companion/entity/PII branch
    nirs_json = next(out_dir.glob("sub-*/**/nirs/*_nirs.json"))
    nirs_snirf = next(out_dir.glob("sub-*/**/nirs/*_nirs.snirf"))
    nirs_opt = next(out_dir.glob("sub-*/**/nirs/*_optodes.tsv"))
    nirs_coord = next(out_dir.glob("sub-*/**/nirs/*_coordsystem.json"))
    nirs_chan = next(out_dir.glob("sub-*/**/nirs/*_channels.tsv"))
    (out_dir / "extra.bin").write_bytes(b"\x00\x01")

    orig_json = nirs_json.read_text(encoding="utf-8")
    orig_snirf = nirs_snirf.read_bytes()
    orig_opt = nirs_opt.read_text(encoding="utf-8")
    orig_coord = nirs_coord.read_text(encoding="utf-8")
    orig_chan = nirs_chan.read_text(encoding="utf-8")

    # Disallowed optodes task- and coordsystem run- filenames fail validation
    bad_opt_file = nirs_json.with_name(f"{nirs_json.name[:-10]}_optodes.tsv")
    bad_coord_file = nirs_json.with_name(f"{nirs_json.name[:-10]}_coordsystem.json")
    bad_opt_file.write_text(orig_opt, encoding="utf-8")
    bad_coord_file.write_text(orig_coord, encoding="utf-8")
    r_bad_ent = validate_bids_nirs_dataset(out_dir)
    assert any("Invalid BIDS-NIRS optodes filename" in e for e in r_bad_ent.errors)
    assert any("Invalid BIDS-NIRS coordsystem filename" in e for e in r_bad_ent.errors)
    bad_opt_file.unlink()
    bad_coord_file.unlink()

    # Invalid *_nirs.json filename without task- entity or malformed token
    bad_nirs_name = nirs_json.with_name("sub-bad01_ses-01_nirs.json")
    bad_nirs_name.write_text(orig_json, encoding="utf-8")
    bad_nirs_tok = nirs_json.with_name("sub-bad01_notentity_nirs.json")
    bad_nirs_tok.write_text(orig_json, encoding="utf-8")
    r_bad_nirs = validate_bids_nirs_dataset(out_dir)
    assert any("Invalid BIDS-NIRS recording filename" in e for e in r_bad_nirs.errors)
    bad_nirs_name.unlink()
    bad_nirs_tok.unlink()

    nirs_json.write_text("{bad", encoding="utf-8")
    assert any("not valid JSON" in e for e in validate_bids_nirs_dataset(out_dir).errors)
    nirs_json.write_text("[]", encoding="utf-8")
    assert any("JSON object" in e for e in validate_bids_nirs_dataset(out_dir).errors)
    nirs_json.write_text(json.dumps({"SamplingFrequency": -1}), encoding="utf-8")
    r_keys = validate_bids_nirs_dataset(out_dir)
    assert any("missing required BIDS-NIRS key" in e for e in r_keys.errors)
    assert any("SamplingFrequency" in e for e in r_keys.errors)
    nirs_json.write_text(orig_json, encoding="utf-8")

    nirs_snirf.write_bytes(b"corrupt-snirf")
    r_corrupt = validate_bids_nirs_dataset(out_dir)
    assert any("Invalid SNIRF" in e for e in r_corrupt.errors)
    assert any("could not be scanned" in f for f in r_corrupt.pii_findings)
    nirs_snirf.unlink()
    nirs_opt.unlink()
    nirs_coord.unlink()
    nirs_chan.unlink()
    r_missing = validate_bids_nirs_dataset(out_dir)
    assert any("Missing matching SNIRF" in e for e in r_missing.errors)
    assert any("Missing matching optodes" in e for e in r_missing.errors)
    assert any("Missing matching coordsystem" in e for e in r_missing.errors)
    assert any("Missing matching channels" in e for e in r_missing.errors)

    nirs_snirf.write_bytes(orig_snirf)
    nirs_opt.write_text("name\nS1\n", encoding="utf-8")
    nirs_coord.write_text("{bad", encoding="utf-8")
    nirs_chan.write_text("name\nc1\n", encoding="utf-8")
    r_bad_comp = validate_bids_nirs_dataset(out_dir)
    assert any("optodes.tsv missing required column" in e for e in r_bad_comp.errors)
    assert any("coordsystem.json is not valid JSON" in e for e in r_bad_comp.errors)
    assert any("channels.tsv missing required column" in e for e in r_bad_comp.errors)

    nirs_coord.write_text("{}", encoding="utf-8")
    assert any("NIRSCoordinateSystem" in e for e in validate_bids_nirs_dataset(out_dir).errors)
    nirs_coord.write_text(
        json.dumps({"NIRSCoordinateSystem": "Other", "NIRSCoordinateUnits": "MM"}),
        encoding="utf-8",
    )
    assert any("NIRSCoordinateUnits" in e for e in validate_bids_nirs_dataset(out_dir).errors)
    nirs_opt.write_text(orig_opt, encoding="utf-8")
    nirs_coord.write_text(orig_coord, encoding="utf-8")
    nirs_chan.write_text(orig_chan, encoding="utf-8")

    # Email & forbidden raw ID in README + orphan subject dir
    (out_dir / "README").write_text("contact leak@example.org raw-id-999\n", encoding="utf-8")
    orphan_dir = out_dir / "sub-orphan01" / "nirs"
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "sub-orphan01_task-t_nirs.json").write_text(orig_json, encoding="utf-8")
    r_pii = validate_bids_nirs_dataset(out_dir, forbidden_raw_ids=("raw-id-999", "  "))
    assert any("Email pattern detected" in f for f in r_pii.pii_findings)
    assert any("Forbidden raw participant identifier" in f for f in r_pii.pii_findings)
    assert any("sub-orphan01" in e and "absent from participants.tsv" in e for e in r_pii.errors)


if __name__ == "__main__":
    dataset = absent_package_folder("h5py") / _DATASET
    result = validate_bids_nirs_dataset(dataset)
    assert not result.valid
    recordings = list(dataset.rglob("*_nirs.snirf"))
    assert len(recordings) == 3
    for recording in recordings:
        assert any(
            recording.name in error and "Invalid SNIRF" in error and "h5py" in error
            for error in result.errors
        )
        assert any(
            recording.name in finding and "could not be scanned" in finding and "h5py" in finding
            for finding in result.pii_findings
        )
