# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 export tests
"""Consent exclusion, subject labels, staging and publication of the BIDS-EEG export."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import CodeType, FunctionType

import pytest

from fluctara.research import (
    BIDS_SPEC_VERSION,
    BidsExportPolicy,
    BidsValidationError,
    ExportPrivacyClassification,
    ResearchConsentError,
    export_bids_eeg_dataset,
    pseudonymise_bids_subject_id,
    read_brainvision_eeg,
)
from tests.bids_support import dataset_snapshot
from tests.bids_support import sample_recording as _sample_recording
from tests.unit._device_events import at_entry


def test_bids_export_excludes_withdrawn_consents_brainvision_roundtrip_and_pii(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Consented participants export as valid BIDS v1.9.0 BrainVision; withdrawn subjects absent."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "a" * 40)

    consented_id = "alice.research@example.org"
    withdrawn_id = "bob.withdrawn@example.org"
    active_consents = {consented_id}

    out_dir = tmp_path / "bids_out"
    manifest = export_bids_eeg_dataset(
        [_sample_recording(consented_id), _sample_recording(withdrawn_id)],
        out_dir,
        policy=BidsExportPolicy(study_name="Fluctara Phase Locking Study"),
        consent_checker=lambda pid: pid in active_consents,
        telemetry_format="jsonl",
    )

    assert manifest.bids_version == BIDS_SPEC_VERSION
    assert manifest.classification is ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
    assert manifest.excluded_without_consent == 1
    assert len(manifest.exported_subjects) == 1
    assert manifest.exported_subjects[0].startswith("sub-")
    assert manifest.validation.valid is True
    assert manifest.validation.errors == ()
    assert manifest.validation.pii_findings == ()
    assert manifest.telemetry_format == "jsonl"
    assert manifest.telemetry_path == "derivatives/fluctara-telemetry/telemetry.jsonl"
    assert (out_dir / manifest.telemetry_path).is_file()
    assert (out_dir / "derivatives" / "fluctara-telemetry" / "dataset_description.json").is_file()
    assert not list(out_dir.glob("sub-*/**/eeg/*_eeg.tsv"))

    vhdr_files = list(out_dir.glob("sub-*/**/eeg/*_eeg.vhdr"))
    assert len(vhdr_files) == 1
    ch_names, sfreq, rows = read_brainvision_eeg(vhdr_files[0])
    assert ch_names == ["Fp1", "O1"]
    assert sfreq == pytest.approx(250.0)
    assert rows[0] == pytest.approx([12.5, -8.25])
    assert rows[1] == pytest.approx([14.0, -7.5])
    assert rows[2] == pytest.approx([10.25, -9.0])

    eeg_json = json.loads(next(out_dir.glob("sub-*/**/eeg/*_eeg.json")).read_text(encoding="utf-8"))
    assert eeg_json["SoftwareFilters"] == "n/a"
    assert eeg_json["PowerLineFrequency"] == 50

    # Confirm withdrawn participant never appears anywhere in the export tree
    withdrawn_sub = pseudonymise_bids_subject_id(withdrawn_id)
    for path in out_dir.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".tsv", ".jsonl", ".vhdr", ".vmrk"}:
            text = path.read_text(encoding="utf-8")
            assert consented_id not in text
            assert withdrawn_id not in text
            assert withdrawn_sub not in text


def test_repeat_export_after_withdrawal_atomically_removes_withdrawn_files_and_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Re-exporting to the same destination removes withdrawn subject files and fails closed."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")

    rec_keep = _sample_recording("subj-keep")
    rec_drop = _sample_recording("subj-withdraw")
    target = tmp_path / "bids_shared_out"

    m1 = export_bids_eeg_dataset(
        (rec_keep, rec_drop),
        target,
        policy=BidsExportPolicy(study_name="Repeat Study"),
        consent_checker=lambda _pid: True,
        telemetry_format="jsonl",
    )
    assert m1.validation.valid
    assert len(m1.exported_subjects) == 2
    assert len(list(target.glob("sub-*"))) == 2

    dropped_sub = pseudonymise_bids_subject_id("subj-withdraw")
    assert (target / dropped_sub).is_dir()

    # Withdraw subj-withdraw and re-export to the exact same destination
    m2 = export_bids_eeg_dataset(
        (rec_keep, rec_drop),
        target,
        policy=BidsExportPolicy(study_name="Repeat Study"),
        consent_checker=lambda pid: pid == "subj-keep",
        telemetry_format="jsonl",
    )
    assert m2.validation.valid
    assert m2.excluded_without_consent == 1
    assert len(m2.exported_subjects) == 1
    sub_dirs = list(target.glob("sub-*"))
    assert [d.name for d in sub_dirs] == [m2.exported_subjects[0]]
    assert not (target / dropped_sub).exists()
    for artifact in target.rglob("*"):
        if artifact.is_file() and artifact.suffix in {".json", ".tsv", ".jsonl", ".vhdr", ".vmrk"}:
            content = artifact.read_text(encoding="utf-8")
            assert dropped_sub not in content
            assert "subj-withdraw" not in content

    # Fail-closed on fresh destination: validation failure leaves zero files on disk
    fresh_failed = tmp_path / "fresh_failed"
    with pytest.raises(BidsValidationError, match="failed validation") as exc_info:
        export_bids_eeg_dataset(
            (rec_keep,),
            fresh_failed,
            policy=BidsExportPolicy(study_name="leak@example.com"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
        )
    assert exc_info.value.report is not None
    assert not exc_info.value.report.valid
    assert not fresh_failed.exists()
    assert not list(tmp_path.glob(".bids-staging-*"))

    # Fail-closed on existing valid target: prior valid export remains intact
    with pytest.raises(BidsValidationError, match="failed validation"):
        export_bids_eeg_dataset(
            (rec_keep,),
            target,
            policy=BidsExportPolicy(study_name="leak@example.com"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
        )
    assert json.loads((target / "dataset_description.json").read_text(encoding="utf-8"))[
        "Name"
    ] == ("Repeat Study")
    assert not list(tmp_path.glob(".bids-staging-*"))

    # Refuses non-BIDS non-empty directory and refuses allow_replace=False
    non_bids = tmp_path / "user_notes"
    non_bids.mkdir()
    (non_bids / "notes.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(FileExistsError, match="non-BIDS"):
        export_bids_eeg_dataset(
            (rec_keep,),
            non_bids,
            policy=BidsExportPolicy(study_name="Safe"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
        )
    assert (non_bids / "notes.txt").read_text(encoding="utf-8") == "keep me"

    with pytest.raises(FileExistsError, match="already exists"):
        export_bids_eeg_dataset(
            (rec_keep,),
            target,
            policy=BidsExportPolicy(study_name="No Replace"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
            allow_replace=False,
        )

    existing_file = tmp_path / "not_a_dir"
    existing_file.write_text("file", encoding="utf-8")
    with pytest.raises(FileExistsError, match="not a directory"):
        export_bids_eeg_dataset(
            (rec_keep,),
            existing_file,
            policy=BidsExportPolicy(study_name="Not Dir"),
            consent_checker=lambda _pid: True,
            telemetry_format="jsonl",
        )


def test_bids_export_refuses_production_missing_hmac_key_and_all_withdrawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production fails closed without a 32-byte HMAC key and refuses empty consent sets."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FLUCTARA_PRIVACY_HMAC_KEY"):
        pseudonymise_bids_subject_id("subject-1")

    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "k" * 40)
    empty_out = tmp_path / "empty_out"
    with pytest.raises(ResearchConsentError):
        export_bids_eeg_dataset(
            [_sample_recording("withdrawn-user")],
            empty_out,
            policy=BidsExportPolicy(study_name="Denied Study"),
            consent_checker=lambda _pid: False,
        )
    assert not empty_out.exists()


def test_an_identified_export_must_be_classified_as_identified_and_the_reverse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Identified labels need the identified classification, and pseudonyms must not carry it."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    rec = _sample_recording("p-class")
    with pytest.raises(ValueError, match="contradicts identified subject labels"):
        export_bids_eeg_dataset(
            [rec],
            tmp_path / "a",
            policy=BidsExportPolicy(study_name="Identified"),
            consent_checker=lambda _pid: True,
            pseudonymise_subjects=False,
        )
    with pytest.raises(ValueError, match="contradicts pseudonymised subject labels"):
        export_bids_eeg_dataset(
            [rec],
            tmp_path / "b",
            policy=BidsExportPolicy(
                study_name="Pseudonymised",
                classification=ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED,
            ),
            consent_checker=lambda _pid: True,
        )
    identified = export_bids_eeg_dataset(
        [rec],
        tmp_path / "c",
        policy=BidsExportPolicy(
            study_name="Identified",
            classification=ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED,
        ),
        consent_checker=lambda _pid: True,
        pseudonymise_subjects=False,
    )
    assert identified.exported_subjects == ("sub-pclass",)


def test_identified_labels_never_merge_two_participants_or_invent_one(tmp_path: Path) -> None:
    """Reject identifiers that would collapse into one subject or an empty label."""
    policy = BidsExportPolicy(
        study_name="Identified",
        classification=ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED,
    )
    with pytest.raises(ValueError, match="would both be exported as sub-p1"):
        export_bids_eeg_dataset(
            [_sample_recording("p-1"), _sample_recording("p1", run_label="02")],
            tmp_path / "merge",
            policy=policy,
            consent_checker=lambda _pid: True,
            pseudonymise_subjects=False,
        )
    with pytest.raises(ValueError, match="has no ASCII letter or digit"):
        export_bids_eeg_dataset(
            [_sample_recording("--")],
            tmp_path / "empty",
            policy=policy,
            consent_checker=lambda _pid: True,
            pseudonymise_subjects=False,
        )
    assert not (tmp_path / "merge").exists()
    assert not (tmp_path / "empty").exists()


def test_two_recordings_of_one_participant_share_one_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A participant's two runs are written under one subject identifier."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    manifest = export_bids_eeg_dataset(
        [
            _sample_recording("p-twice", run_label="01"),
            _sample_recording("p-twice", run_label="02"),
        ],
        tmp_path / "twice",
        policy=BidsExportPolicy(study_name="Two runs"),
        consent_checker=lambda _pid: True,
    )
    assert manifest.exported_subjects == (pseudonymise_bids_subject_id("p-twice"),)
    assert len([f for f in manifest.files if f.endswith("_eeg.vhdr")]) == 2


@pytest.mark.parametrize("replace", [False, True], ids=["new", "replacement"])
def test_failed_eeg_publication_restores_destination(tmp_path: Path, replace: bool) -> None:
    """Lose the validated directory during publication and verify rollback byte for byte."""
    root = tmp_path / "exports"
    root.mkdir()
    target = root / "study"
    if replace:
        initial = export_bids_eeg_dataset(
            [_sample_recording("initial-subject")],
            target,
            policy=BidsExportPolicy(study_name="Initial Study"),
            consent_checker={"initial-subject"}.__contains__,
        )
        assert initial.validation.valid
    original = dataset_snapshot(root)
    held = tmp_path / "held"
    attempts: list[Path] = []
    cleanup = shutil.rmtree
    assert isinstance(cleanup, FunctionType)
    cleanup_entry = cleanup.__code__

    def displace_staging(code: CodeType) -> None:
        """Move real files out of reach of rename, then return them for normal cleanup."""
        if code is cleanup_entry:
            if held.exists():
                held.rename(attempts[0])
        elif not target.exists() and not held.exists():
            # On replacement the old study has already moved into its backup.
            (staging,) = root.glob(".bids-staging-*")
            assert len(list(root.glob(".bids-backup-*"))) == int(replace)
            attempts.append(staging)
            staging.rename(held)

    with (
        at_entry(displace_staging, Path.rename.__code__, cleanup_entry),
        pytest.raises(FileNotFoundError) as failure,
    ):
        export_bids_eeg_dataset(
            [_sample_recording("new-subject")],
            target,
            policy=BidsExportPolicy(study_name="New Study"),
            consent_checker={"new-subject"}.__contains__,
        )
    assert len(attempts) == 1
    assert failure.value.filename == str(attempts[0])
    assert not held.exists()
    assert dataset_snapshot(root) == original
