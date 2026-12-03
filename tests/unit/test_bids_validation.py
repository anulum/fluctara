# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 validation tests
"""The official validator never passes by accident, and malformed tables are errors, not crashes."""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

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
    run_official_bids_validator,
    validate_bids_eeg_dataset,
    write_brainvision_eeg,
)
from tests.bids_support import sample_recording as _sample_recording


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
        consent_checker=lambda _pid: True,
    )
    return root


@pytest.mark.parametrize("slow_call", ["--version", "--json"])
def test_a_validator_that_times_out_is_a_run_with_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, slow_call: str
) -> None:
    """A timeout in either validator call is reported as a run with one error (v2 raised)."""

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[1] == slow_call:
            raise subprocess.TimeoutExpired(args, 60)
        return subprocess.CompletedProcess(args, 0, stdout='{"issues": {"errors": []}}', stderr="")

    monkeypatch.setattr(subprocess, "run", _run)
    ran, errors, version = run_official_bids_validator(tmp_path, validator_bin="bids-validator")
    assert ran is True
    assert errors == ("Official bids-validator timed out after 60 s.",)
    assert version is None


def test_a_validator_that_cannot_start_its_main_run_is_a_run_with_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An OSError from the validation run itself is an error, not an exception (v2 caught it only
    for ``--version``).
    """

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[1] == "--json":
            raise OSError("exec format error")
        return subprocess.CompletedProcess(args, 0, stdout="1.14.0\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _run)
    ran, errors, _version = run_official_bids_validator(tmp_path, validator_bin="bids-validator")
    assert ran is True
    assert errors == ("Official bids-validator failed to execute: exec format error",)


def test_a_required_validator_that_times_out_fails_the_dataset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A required validator that times out makes the dataset invalid."""
    root = _dataset(tmp_path)

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, 15)

    monkeypatch.setattr(subprocess, "run", _run)
    report = validate_bids_eeg_dataset(
        root, require_official_validator=True, official_validator_bin="bids-validator"
    )
    assert not report.valid
    assert report.official_validator_ran
    assert "Official bids-validator timed out after 15 s." in report.errors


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


def test_the_validator_report_is_found_after_other_json_objects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The report is read from the first JSON object that carries ``issues``."""

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        output = '{"progress": 1}\n{"issues": {"errors": [{"key": "X", "reason": "bad"}]}}'
        return subprocess.CompletedProcess(args, 1, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", _run)
    ran, errors, _version = run_official_bids_validator(tmp_path, validator_bin="bids-validator")
    assert ran is True
    assert errors == ("Official bids-validator [X]: bad",)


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


def test_json_output_without_a_report_is_a_failed_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """JSON output without an ``issues`` report counts as a failed validator run."""

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout='{"status": "done"}', stderr="")

    monkeypatch.setattr(subprocess, "run", _run)
    ran, errors, _version = run_official_bids_validator(tmp_path, validator_bin="bids-validator")
    assert ran is True
    assert errors == (
        "Official bids-validator failed (rc=0): "
        "Official bids-validator did not emit a parseable JSON report.",
    )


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
        consent_checker=lambda _: True,
        policy=BidsExportPolicy(study_name="Guard Suite"),
        telemetry_format="jsonl",
    )
    assert manifest.validation.valid

    with pytest.raises(ValueError, match="Unsupported telemetry_format"):
        export_bids_eeg_dataset(
            recordings=[rec],
            output_dir=tmp_path / "bad_fmt",
            consent_checker=lambda _: True,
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


def test_official_bids_validator_hook_and_fail_closed_requirement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Official validator hook parses JSON issues and fails closed when required but absent."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    out = tmp_path / "bids_official"
    manifest = export_bids_eeg_dataset(
        [_sample_recording("official-subj-1")],
        out,
        policy=BidsExportPolicy(study_name="Official Validator Study"),
        consent_checker=lambda _pid: True,
        telemetry_format="jsonl",
    )
    assert manifest.validation.valid

    # If real official bids-validator is configured via env or PATH, verify it reports 0 errors
    configured_bin = os.environ.get("FLUCTARA_BIDS_VALIDATOR_BIN") or shutil.which("bids-validator")
    if configured_bin:
        real_report = validate_bids_eeg_dataset(
            out,
            require_official_validator=True,
            official_validator_bin=configured_bin,
        )
        assert real_report.official_validator_ran is True
        assert real_report.official_validator_version is not None
        assert real_report.valid is True
        assert real_report.errors == ()

    # Deterministic check: required official validator missing -> fails closed
    monkeypatch.delenv("FLUCTARA_BIDS_VALIDATOR_BIN", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    rep_missing = validate_bids_eeg_dataset(out, require_official_validator=True)
    assert not rep_missing.valid
    assert not rep_missing.official_validator_ran
    assert any("Official bids-validator is required" in err for err in rep_missing.errors)

    # Deterministic check: official validator returning a BIDS JSON error fails validation
    def _fake_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "--version" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="1.14.14\n", stderr="")
        payload = {
            "issues": {
                "errors": [
                    {
                        "key": "EEG_SIDECAR_MISSING_SOFTWARE_FILTERS",
                        "reason": "SoftwareFilters is required.",
                    }
                ],
                "warnings": [],
            }
        }
        return subprocess.CompletedProcess(
            argv, 1, stdout="preamble warning\n" + json.dumps(payload), stderr=""
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)
    ran, errs, ver = run_official_bids_validator(out, validator_bin="/fake/bids-validator")
    assert ran is True
    assert ver == "1.14.14"
    assert len(errs) == 1
    assert "EEG_SIDECAR_MISSING_SOFTWARE_FILTERS" in errs[0]


def test_brainvision_reader_and_official_validator_error_branches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover BrainVision header/marker/binary corruption and validator CLI error paths."""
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

    # Official validator OSError, non-JSON stdout, and non-dict error entries
    def _raise_os(_argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        raise OSError("exec failed")

    monkeypatch.setattr(subprocess, "run", _raise_os)
    ran, errs, ver = run_official_bids_validator(tmp_path, validator_bin="/fake/bin")
    assert ran is True and ver is None and "failed to execute" in errs[0]

    def _non_json(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        if "--version" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(argv, 2, stdout="not json {broken", stderr="")

    monkeypatch.setattr(subprocess, "run", _non_json)
    ran2, errs2, ver2 = run_official_bids_validator(tmp_path, validator_bin="/fake/bin")
    assert ran2 is True and ver2 is None and "parseable JSON" in errs2[0]

    def _string_issue(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        if "--version" in argv:
            return subprocess.CompletedProcess(argv, 0, stdout="1.14.14\n", stderr="")
        return subprocess.CompletedProcess(
            argv, 1, stdout=json.dumps({"issues": {"errors": ["raw string error"]}}), stderr=""
        )

    monkeypatch.setattr(subprocess, "run", _string_issue)
    rep_official = validate_bids_eeg_dataset(tmp_path, official_validator_bin="/fake/bin")
    assert not rep_official.valid
    assert any("raw string error" in err for err in rep_official.errors)


def test_validator_structural_matrix_and_optional_companion_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover remaining structural validator errors, rollback restore, and companion codecs."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")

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

    # Atomic publish rename failure restores prior valid backup cleanly
    target = tmp_path / "atomic_target"
    rec = _sample_recording("atomic-subj")
    export_bids_eeg_dataset(
        [rec],
        target,
        policy=BidsExportPolicy(study_name="Initial Study"),
        consent_checker=lambda _pid: True,
        telemetry_format="jsonl",
    )
    real_rename = Path.rename

    def _fail_staging_rename(self: Path, dst: Path) -> Path:
        if self.name.startswith(".bids-staging-"):
            raise OSError("simulated rename failure")
        return real_rename(self, dst)

    monkeypatch.setattr(Path, "rename", _fail_staging_rename)
    with pytest.raises(OSError, match="simulated rename failure"):
        export_bids_eeg_dataset(
            [rec],
            target,
            policy=BidsExportPolicy(study_name="Replacement Study"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
        )
    monkeypatch.setattr(Path, "rename", real_rename)
    assert json.loads((target / "dataset_description.json").read_text(encoding="utf-8"))[
        "Name"
    ] == ("Initial Study")

    # Exercise Parquet and HDF5 companion code paths + Parquet PII scan even when optional
    # packages are absent in Python-only CI runs
    try:
        importlib.import_module("pyarrow")
        has_pa = True
    except ImportError:
        has_pa = False
    try:
        importlib.import_module("h5py")
        has_h5 = True
    except ImportError:
        has_h5 = False

    if not has_pa or not has_h5:
        from types import SimpleNamespace

        real_import = importlib.import_module

        class _FakeField:
            def __init__(self, name: str, ftype: str) -> None:
                self.name = name
                self.type = ftype

        class _FakeTable:
            def __init__(self, rows: list[dict[str, Any]], schema: list[_FakeField]) -> None:
                self._rows = rows
                self.schema = schema

            def to_pylist(self) -> list[dict[str, Any]]:
                return list(self._rows)

        fake_pa = SimpleNamespace(
            string=lambda: "string",
            int64=lambda: "int64",
            float64=lambda: "double",
            schema=lambda spec: [_FakeField(n, t) for n, t in spec],
            Table=SimpleNamespace(from_pylist=lambda rows, schema: _FakeTable(rows, schema)),
        )

        def _fake_write_table(tbl: _FakeTable, path: Path) -> None:
            payload = {
                "schema": [[f.name, f.type] for f in tbl.schema],
                "rows": tbl.to_pylist(),
            }
            path.write_text(json.dumps(payload), encoding="utf-8")

        def _fake_read_table(path: Path) -> _FakeTable:
            payload = json.loads(path.read_text(encoding="utf-8"))
            schema = [_FakeField(n, t) for n, t in payload["schema"]]
            return _FakeTable(payload["rows"], schema)

        fake_pq = SimpleNamespace(write_table=_fake_write_table, read_table=_fake_read_table)

        class _FakeGroup:
            def __init__(self) -> None:
                self.attrs: dict[str, Any] = {}
                self.datasets: dict[str, Any] = {}

            def create_dataset(self, name: str, data: Any) -> None:
                self.datasets[name] = data

        class _FakeH5File:
            def __init__(self, path: Path, _mode: str) -> None:
                self.path = path
                self.attrs: dict[str, Any] = {}
                self.groups: dict[str, _FakeGroup] = {}

            def create_group(self, name: str) -> _FakeGroup:
                grp = _FakeGroup()
                self.groups[name] = grp
                return grp

            def __enter__(self) -> _FakeH5File:
                return self

            def __exit__(self, *_exc: object) -> None:
                self.path.write_bytes(b"HDF5")

        fake_h5 = SimpleNamespace(File=_FakeH5File)

        def _stub_import(name: str, package: str | None = None) -> Any:
            if name == "pyarrow" and not has_pa:
                return fake_pa
            if name == "pyarrow.parquet" and not has_pa:
                return fake_pq
            if name == "h5py" and not has_h5:
                return fake_h5
            return real_import(name, package)

        monkeypatch.setattr(importlib, "import_module", _stub_import)
        if not has_pa:
            pq_out = tmp_path / "stub_pq"
            m_pq = export_bids_eeg_dataset(
                [rec],
                pq_out,
                policy=BidsExportPolicy(study_name="Stub Parquet"),
                consent_checker=lambda _pid: True,
                telemetry_format="parquet",
            )
            assert m_pq.validation.valid
            schema_types, pq_rows = read_telemetry_parquet(pq_out / m_pq.telemetry_path)
            assert schema_types["sample_index"] == "int64"
            assert len(pq_rows) == 6
            # Without pyarrow the Parquet telemetry cannot be scanned, so the dataset fails closed.
            monkeypatch.setattr(importlib, "import_module", real_import)
            unscanned = validate_bids_eeg_dataset(pq_out)
            assert not unscanned.valid
            assert any("could not be scanned" in finding for finding in unscanned.pii_findings)
            monkeypatch.setattr(importlib, "import_module", _stub_import)
        if not has_h5:
            h5_out = tmp_path / "stub_h5"
            m_h5 = export_bids_eeg_dataset(
                [rec],
                h5_out,
                policy=BidsExportPolicy(study_name="Stub HDF5"),
                consent_checker=lambda _pid: True,
                telemetry_format="hdf5",
            )
            assert m_h5.validation.valid
        monkeypatch.setattr(importlib, "import_module", real_import)
