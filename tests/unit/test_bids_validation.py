# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 validation tests
"""Check exported datasets, damaged recordings and malformed tables."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fluctara.research import (
    BidsChannelSpec,
    BidsEegRecording,
    BidsEventRecord,
    BidsExportPolicy,
    export_bids_eeg_dataset,
    pseudonymise_bids_subject_id,
    read_brainvision_eeg,
    read_telemetry_parquet,
    validate_bids_eeg_dataset,
    write_brainvision_eeg,
)
from tests.bids_support import sample_recording as _sample_recording
from tests.device_driver_installation import absent_package_folder, check_installation


def _dataset(tmp_path: Path) -> Path:
    """Export a valid one-subject dataset and return its root."""
    root = tmp_path / "bids"
    export_bids_eeg_dataset(
        [
            BidsEegRecording(
                participant_id="p-valid",
                task_name="rest",
                sampling_frequency_hz=2.0,
                channels=(BidsChannelSpec(name="Cz", sampling_frequency_hz=2.0),),
                samples_uv=((1.0,), (2.0,)),
                events=(BidsEventRecord(onset_s=0.0, duration_s=0.0, trial_type="start"),),
            )
        ],
        root,
        policy=BidsExportPolicy(study_name="Validation"),
        consent_checker={"p-valid"}.__contains__,
    )
    return root


def test_non_numeric_event_timing_is_reported_not_raised(tmp_path: Path) -> None:
    """An ``n/a`` onset is a validation error rather than a ``ValueError`` from the validator."""
    root = _dataset(tmp_path)
    events = next(root.glob("sub-*/**/eeg/*_events.tsv"))
    events.write_text("onset\tduration\ttrial_type\tvalue\nn/a\t0\tstart\tn/a\n", encoding="utf-8")
    report = validate_bids_eeg_dataset(root)
    assert not report.valid
    assert f"{events.name} contains non-numeric onset or duration." in report.errors


def test_a_missing_root_is_an_invalid_report(tmp_path: Path) -> None:
    """Validating a path that is not a directory returns one clear error."""
    report = validate_bids_eeg_dataset(tmp_path / "absent")
    assert not report.valid
    assert report.errors == (f"Dataset root {tmp_path / 'absent'} is not a directory.",)
    assert report.checked_files == ()


def test_an_edf_primary_recording_satisfies_the_recording_check(tmp_path: Path) -> None:
    """An EDF file is an accepted primary recording when no BrainVision header exists."""
    root = _dataset(tmp_path)
    vhdr = next(root.glob("sub-*/**/eeg/*_eeg.vhdr"))
    stem = vhdr.name[: -len("_eeg.vhdr")]
    for suffix in (".vhdr", ".vmrk", ".eeg"):
        vhdr.with_name(f"{stem}_eeg{suffix}").unlink()
    vhdr.with_name(f"{stem}_eeg.edf").write_bytes(b"0       ")
    report = validate_bids_eeg_dataset(root)
    assert not [e for e in report.errors if "primary recording" in e]


def test_brainvision_and_validator_reject_every_malformed_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify dataclass guards, BrainVision corruption, legacy TSV rejection, and PII scanner."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")

    # Input guards
    with pytest.raises(ValueError, match="Channel name"):
        BidsChannelSpec(name=" ")
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        BidsChannelSpec(name="Fp1", sampling_frequency_hz=0.0)
    with pytest.raises(ValueError, match="status"):
        BidsChannelSpec(name="Fp1", status="unknown")
    with pytest.raises(ValueError, match="onset_s"):
        BidsEventRecord(onset_s=-1.0, duration_s=1.0, trial_type="a")
    with pytest.raises(ValueError, match="duration_s"):
        BidsEventRecord(onset_s=0.0, duration_s=-0.5, trial_type="a")
    with pytest.raises(ValueError, match="trial_type"):
        BidsEventRecord(onset_s=0.0, duration_s=0.5, trial_type=" ")

    valid_ch = (BidsChannelSpec(name="Fz", sampling_frequency_hz=250.0),)
    valid_ev = (BidsEventRecord(onset_s=0.0, duration_s=1.0, trial_type="rest"),)

    with pytest.raises(ValueError, match="participant_id"):
        BidsEegRecording("   ", "rest", 250.0, valid_ch, ((1.0,),), valid_ev)
    with pytest.raises(ValueError, match="alphanumeric"):
        BidsEegRecording("u1", "bad_task!", 250.0, valid_ch, ((1.0,),), valid_ev)
    with pytest.raises(ValueError, match="session_label"):
        BidsEegRecording("u1", "rest", 250.0, valid_ch, ((1.0,),), valid_ev, session_label="bad-1")
    with pytest.raises(ValueError, match="run_label"):
        BidsEegRecording("u1", "rest", 250.0, valid_ch, ((1.0,),), valid_ev, run_label="bad_1")
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        BidsEegRecording("u1", "rest", 0.0, valid_ch, ((1.0,),), valid_ev)
    with pytest.raises(ValueError, match="50.0 or 60.0"):
        BidsEegRecording(
            "u1", "rest", 250.0, valid_ch, ((1.0,),), valid_ev, power_line_frequency_hz=45.0
        )
    with pytest.raises(ValueError, match="software_filters"):
        BidsEegRecording("u1", "rest", 250.0, valid_ch, ((1.0,),), valid_ev, software_filters={})
    with pytest.raises(ValueError, match="channel"):
        BidsEegRecording("u1", "rest", 250.0, (), ((1.0,),), valid_ev)
    with pytest.raises(ValueError, match="sample row"):
        BidsEegRecording("u1", "rest", 250.0, valid_ch, (), valid_ev)
    with pytest.raises(ValueError, match="match the number of channels"):
        BidsEegRecording(
            "u1", "rest", 250.0, (BidsChannelSpec("Fp1"), BidsChannelSpec("O1")), ((1.0,),)
        )
    with pytest.raises(ValueError, match="finite"):
        BidsEegRecording("u1", "rest", 250.0, valid_ch, ((float("nan"),),))
    with pytest.raises(ValueError, match="study_name"):
        BidsExportPolicy(study_name="   ")
    with pytest.raises(ValueError, match="raw_participant_id"):
        pseudonymise_bids_subject_id("  ")

    # BrainVision direct guards
    bv_dir = tmp_path / "bv_guards"
    bv_dir.mkdir()
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        write_brainvision_eeg(
            bv_dir, "s", channels=valid_ch, samples_uv=((1.0,),), sampling_frequency_hz=0.0
        )
    with pytest.raises(ValueError, match="at least one channel"):
        write_brainvision_eeg(
            bv_dir, "s", channels=(), samples_uv=((1.0,),), sampling_frequency_hz=250.0
        )
    with pytest.raises(ValueError, match="at least one sample row"):
        write_brainvision_eeg(
            bv_dir, "s", channels=valid_ch, samples_uv=(), sampling_frequency_hz=250.0
        )
    with pytest.raises(ValueError, match="channel count"):
        write_brainvision_eeg(
            bv_dir, "s", channels=valid_ch, samples_uv=((1.0, 2.0),), sampling_frequency_hz=250.0
        )
    with pytest.raises(ValueError, match="finite"):
        write_brainvision_eeg(
            bv_dir,
            "s",
            channels=valid_ch,
            samples_uv=((float("inf"),),),
            sampling_frequency_hz=250.0,
        )

    # Export clean dataset then test every corruption path
    rec = _sample_recording(
        "raw-user-secret-77",
        software_filters={"Bandpass": {"LowCutoff": 0.5, "HighCutoff": 45.0}},
    )
    out = tmp_path / "bids_clean"
    manifest = export_bids_eeg_dataset(
        recordings=[rec],
        output_dir=out,
        consent_checker={rec.participant_id}.__contains__,
        policy=BidsExportPolicy(study_name="Guard Suite"),
        telemetry_format="jsonl",
    )
    assert manifest.validation.valid

    with pytest.raises(ValueError, match="Unsupported telemetry_format"):
        export_bids_eeg_dataset(
            recordings=[rec],
            output_dir=tmp_path / "bad_fmt",
            consent_checker={rec.participant_id}.__contains__,
            policy=BidsExportPolicy(study_name="Guard Suite"),
            telemetry_format="xml",
        )

    assert not validate_bids_eeg_dataset(tmp_path / "does_not_exist").valid

    # Negative control: injecting legacy _eeg.tsv MUST fail validation
    vhdr_path = next(out.glob("sub-*/**/eeg/*_eeg.vhdr"))
    legacy_tsv = vhdr_path.with_suffix(".tsv")
    legacy_tsv.write_text("Fp1\tO1\n1.0\t2.0\n", encoding="utf-8")
    rep_tsv = validate_bids_eeg_dataset(out)
    assert not rep_tsv.valid
    assert any("_eeg.tsv" in err for err in rep_tsv.errors)
    legacy_tsv.unlink()

    # Corrupt BrainVision binary truncation & missing marker file
    eeg_bin = vhdr_path.with_suffix(".eeg")
    orig_bin = eeg_bin.read_bytes()
    eeg_bin.write_bytes(b"\x00\x01\x02")
    rep_trunc = validate_bids_eeg_dataset(out)
    assert not rep_trunc.valid
    assert any("Malformed BrainVision" in err for err in rep_trunc.errors)
    eeg_bin.write_bytes(orig_bin)

    vmrk_path = vhdr_path.with_suffix(".vmrk")
    orig_vmrk = vmrk_path.read_text(encoding="utf-8")
    vmrk_path.unlink()
    rep_vmrk = validate_bids_eeg_dataset(out)
    assert any("Missing BrainVision marker file" in err for err in rep_vmrk.errors)
    vmrk_path.write_text(orig_vmrk, encoding="utf-8")

    # Missing SoftwareFilters & bad PowerLineFrequency
    eeg_json = next(out.glob("sub-*/**/eeg/*_eeg.json"))
    orig_eeg = eeg_json.read_text(encoding="utf-8")
    bad_meta = json.loads(orig_eeg)
    del bad_meta["SoftwareFilters"]
    bad_meta["SamplingFrequency"] = -5
    bad_meta["PowerLineFrequency"] = 55
    eeg_json.write_text(json.dumps(bad_meta), encoding="utf-8")
    rep_meta = validate_bids_eeg_dataset(out)
    assert any("SoftwareFilters" in err for err in rep_meta.errors)
    assert any("SamplingFrequency" in err for err in rep_meta.errors)
    assert any("PowerLineFrequency" in err for err in rep_meta.errors)
    eeg_json.write_text(orig_eeg, encoding="utf-8")

    # Corrupt channels & events & PII leak (email, phone, raw ID)
    ch_tsv = next(out.glob("sub-*/**/eeg/*_channels.tsv"))
    ev_tsv = next(out.glob("sub-*/**/eeg/*_events.tsv"))
    orig_ch = ch_tsv.read_text(encoding="utf-8")
    orig_ev = ev_tsv.read_text(encoding="utf-8")
    ch_tsv.write_text("name\ttype\tunits\nWrongCh\tEEG\tuV\n", encoding="utf-8")
    ev_tsv.write_text(
        "onset\tduration\ttrial_type\tvalue\n"
        "2.0\t0.5\tcue\t+41 79 123 45 67\n"
        "1.0\t0.5\traw-user-secret-77\tpatient@clinic.org\n",
        encoding="utf-8",
    )
    rep_corrupt = validate_bids_eeg_dataset(out, forbidden_raw_ids=("raw-user-secret-77",))
    assert any("do not match BrainVision" in e for e in rep_corrupt.errors)
    assert any("non-monotonic" in e for e in rep_corrupt.errors)
    assert any("Email pattern" in f for f in rep_corrupt.pii_findings)
    assert any("Phone pattern" in f for f in rep_corrupt.pii_findings)
    assert any("Forbidden raw participant identifier" in f for f in rep_corrupt.pii_findings)
    ch_tsv.write_text(orig_ch, encoding="utf-8")
    ev_tsv.write_text(orig_ev, encoding="utf-8")
    assert validate_bids_eeg_dataset(out).valid


def test_brainvision_reader_rejects_damaged_headers_markers_and_samples(tmp_path: Path) -> None:
    """Report the broken BrainVision component before reading any later components."""
    import struct

    bad_magic = tmp_path / "bad.vhdr"
    bad_magic.write_text("not a header\n", encoding="utf-8")
    with pytest.raises(ValueError, match="header magic"):
        read_brainvision_eeg(bad_magic)

    incomplete = tmp_path / "inc.vhdr"
    incomplete.write_text(
        "Brain Vision Data Exchange Header File Version 1.0\n"
        "line without equals\n"
        "[Common Infos]\nDataFile=a.eeg\nMarkerFile=a.vmrk\n"
        "DataFormat=ASCII\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unsupported or malformed"):
        read_brainvision_eeg(incomplete)

    valid_vhdr = tmp_path / "ok.vhdr"
    valid_vhdr.write_text(
        "Brain Vision Data Exchange Header File Version 1.0\n"
        "[Common Infos]\nDataFile=ok.eeg\nMarkerFile=ok.vmrk\n"
        "DataFormat=BINARY\nDataOrientation=MULTIPLEXED\n"
        "NumberOfChannels=1\nSamplingInterval=4000\n"
        "[Binary Infos]\nBinaryFormat=IEEE_FLOAT_32\n"
        "[Channel Infos]\nCh1=Fp1,,1,uV\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="DataFile"):
        read_brainvision_eeg(valid_vhdr)

    (tmp_path / "ok.eeg").write_bytes(struct.pack("<1f", float("nan")))
    with pytest.raises(ValueError, match="MarkerFile"):
        read_brainvision_eeg(valid_vhdr)

    (tmp_path / "ok.vmrk").write_text("bad marker magic\n", encoding="utf-8")
    with pytest.raises(ValueError, match="marker file header"):
        read_brainvision_eeg(valid_vhdr)

    (tmp_path / "ok.vmrk").write_text(
        "Brain Vision Data Exchange Marker File, Version 1.0\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="non-finite"):
        read_brainvision_eeg(valid_vhdr)


def test_validator_rejects_incomplete_brainvision_datasets(tmp_path: Path) -> None:
    """Reject malformed descriptions, orphaned sidecars and missing binary recordings."""
    # Empty/corrupt dataset_description.json & participants.tsv & orphan/missing sub dirs
    bad_root = tmp_path / "bad_root"
    bad_root.mkdir()
    (bad_root / "dataset_description.json").write_text("{broken", encoding="utf-8")
    (bad_root / "participants.tsv").write_text("bad_col\nfoo\n", encoding="utf-8")
    rep1 = validate_bids_eeg_dataset(bad_root)
    assert any("not valid JSON" in e for e in rep1.errors)
    assert any("participant_id" in e for e in rep1.errors)

    (bad_root / "dataset_description.json").write_text(
        json.dumps({"BIDSVersion": "1.0.0", "DatasetType": "other"}), encoding="utf-8"
    )
    (bad_root / "participants.tsv").write_text(
        "participant_id\nbad_label\nsub-missing01\n", encoding="utf-8"
    )
    orphan_eeg = bad_root / "sub-orphan01" / "eeg"
    orphan_eeg.mkdir(parents=True)
    (orphan_eeg / "sub-orphan01_task-t_eeg.json").write_text("{broken", encoding="utf-8")
    rep2 = validate_bids_eeg_dataset(bad_root)
    assert any("BIDSVersion" in e for e in rep2.errors)
    assert any("missing required 'Name'" in e for e in rep2.errors)
    assert any("DatasetType" in e for e in rep2.errors)
    assert any("Invalid BIDS subject label" in e for e in rep2.errors)
    assert any("absent from participants.tsv" in e for e in rep2.errors)
    assert any("no directory on disk" in e for e in rep2.errors)
    assert any("not valid JSON" in e for e in rep2.errors)

    # Missing .eeg binary, missing primary recording, missing channels/events TSVs
    (orphan_eeg / "sub-orphan01_task-t_eeg.json").write_text(
        json.dumps(
            {
                "TaskName": "t",
                "SamplingFrequency": 250.0,
                "PowerLineFrequency": 50,
                "EEGReference": "CMS/DRL",
                "RecordingType": "continuous",
                "SoftwareFilters": "n/a",
            }
        ),
        encoding="utf-8",
    )
    rep3 = validate_bids_eeg_dataset(bad_root)
    assert any("Missing BIDS-EEG v1.9.0 primary recording" in e for e in rep3.errors)
    assert any("Missing matching channels TSV" in e for e in rep3.errors)
    assert any("Missing matching events TSV" in e for e in rep3.errors)

    (orphan_eeg / "sub-orphan01_task-t_eeg.vhdr").write_text(
        "Brain Vision Data Exchange Header File Version 1.0\n", encoding="utf-8"
    )
    (orphan_eeg / "sub-orphan01_task-t_channels.tsv").write_text("bad\nFp1\n", encoding="utf-8")
    (orphan_eeg / "sub-orphan01_task-t_events.tsv").write_text("bad\n0\n", encoding="utf-8")
    rep4 = validate_bids_eeg_dataset(bad_root)
    assert any("Missing BrainVision binary file" in e for e in rep4.errors)
    assert any("missing required column" in e for e in rep4.errors)


def test_bids_validation_requires_a_readable_parquet_companion(tmp_path: Path) -> None:
    """Check privacy scan refusal on a validated dataset in an installation without PyArrow."""
    rec = _sample_recording("atomic-subj")
    pq_out = tmp_path / "real_pq"
    m_pq = export_bids_eeg_dataset(
        [rec],
        pq_out,
        policy=BidsExportPolicy(study_name="Real Parquet"),
        consent_checker={rec.participant_id}.__contains__,
        telemetry_format="parquet",
    )
    assert m_pq.validation.valid
    schema_types, pq_rows = read_telemetry_parquet(pq_out / m_pq.telemetry_path)
    assert schema_types["sample_index"] == "int64"
    assert len(pq_rows) == 6

    check_installation(tmp_path, "absent", __file__, m_pq.telemetry_path, driver="pyarrow")
    assert validate_bids_eeg_dataset(pq_out).valid


def test_bids_validation_accepts_hdf5_companion(tmp_path: Path) -> None:
    """Validate a complete HDF5 dataset using the installed writer."""
    rec = _sample_recording("atomic-subj")
    h5_out = tmp_path / "real_h5"
    m_h5 = export_bids_eeg_dataset(
        [rec],
        h5_out,
        policy=BidsExportPolicy(study_name="Real HDF5"),
        consent_checker={rec.participant_id}.__contains__,
        telemetry_format="hdf5",
    )
    assert m_h5.validation.valid


if __name__ == "__main__":
    import sys

    dataset = absent_package_folder("pyarrow") / "real_pq"
    relative = sys.argv[3]
    assert (dataset / relative).is_file()
    unscanned = validate_bids_eeg_dataset(dataset)
    assert not unscanned.valid
    assert not unscanned.errors
    assert unscanned.pii_findings == (
        f"Parquet file {relative} could not be scanned without pyarrow.",
    )
