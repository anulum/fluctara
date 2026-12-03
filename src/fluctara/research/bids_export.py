# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 dataset export
"""Export consented EEG recordings as a validated BIDS-EEG v1.9.0 dataset.

:func:`export_bids_eeg_dataset` keeps only recordings whose participant holds research
export consent, labels each subject with an HMAC-SHA256 pseudonym (or, for an identified
export, with the participant's own alphanumeric id), writes every file into a fresh
sibling staging directory, validates it fail-closed with
:func:`fluctara.research.bids_validation.validate_bids_eeg_dataset`, and only then
replaces the destination.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from fluctara.config import require_privacy_hmac_key
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
    BidsEegRecording,
    BidsExportManifest,
    BidsExportPolicy,
    BidsValidationError,
    ExportPrivacyClassification,
    ResearchConsentError,
)
from fluctara.research.bids_telemetry import write_telemetry_companion
from fluctara.research.bids_validation import validate_bids_eeg_dataset
from fluctara.research.brainvision import write_brainvision_eeg

_DEV_ONLY_BIDS_HMAC_KEY = b"fluctara-dev-only-bids-pseudonym-key-not-for-production"


def pseudonymise_bids_subject_id(raw_participant_id: str) -> str:
    """Derive a deterministic BIDS subject identifier, ``sub-`` and 16 HMAC-SHA256 hex digits.

    The key comes from :func:`fluctara.config.require_privacy_hmac_key`, so production
    fails closed unless ``FLUCTARA_PRIVACY_HMAC_KEY`` holds at least 32 bytes.

    Parameters
    ----------
    raw_participant_id : str
        Internal participant identifier to pseudonymise.

    Returns
    -------
    str
        The pseudonymous subject identifier.

    Raises
    ------
    ValueError
        When the identifier is blank.
    """
    if not raw_participant_id.strip():
        raise ValueError("raw_participant_id must be non-empty.")
    key = require_privacy_hmac_key("bids_eeg_export", _DEV_ONLY_BIDS_HMAC_KEY)
    digest = hmac.new(
        key,
        f"fluctara-bids-subject-v1:{raw_participant_id}".encode(),
        hashlib.sha256,
    ).hexdigest()[:16]
    return f"sub-{digest}"


def identified_bids_subject_id(raw_participant_id: str) -> str:
    """Return the identified BIDS subject id: ``sub-`` and the id's ASCII letters and digits.

    Parameters
    ----------
    raw_participant_id : str
        Internal participant identifier.

    Returns
    -------
    str
        The subject identifier.

    Raises
    ------
    ValueError
        When the identifier has no ASCII letter or digit to keep.
    """
    cleaned = "".join(ch for ch in raw_participant_id if ch.isascii() and ch.isalnum())
    if not cleaned:
        raise ValueError(
            f"Participant id {raw_participant_id!r} has no ASCII letter or digit for a BIDS label."
        )
    return f"sub-{cleaned}"


def _subject_ids(recordings: Sequence[BidsEegRecording], *, pseudonymise: bool) -> dict[str, str]:
    """Map every participant to its subject identifier, refusing two participants on one.

    Parameters
    ----------
    recordings : Sequence[BidsEegRecording]
        The consented recordings.
    pseudonymise : bool
        Whether the identifiers are HMAC pseudonyms or the participants' own ids.

    Returns
    -------
    dict[str, str]
        Subject identifier by raw participant id.

    Raises
    ------
    ValueError
        When two different participants would share one subject identifier.
    """
    label = pseudonymise_bids_subject_id if pseudonymise else identified_bids_subject_id
    by_participant: dict[str, str] = {}
    owner: dict[str, str] = {}
    for rec in recordings:
        if rec.participant_id in by_participant:
            continue
        sub_id = label(rec.participant_id)
        if sub_id in owner:
            raise ValueError(
                f"Participants {owner[sub_id]!r} and {rec.participant_id!r} would both be "
                f"exported as {sub_id}; refusing to merge their recordings."
            )
        owner[sub_id] = rec.participant_id
        by_participant[rec.participant_id] = sub_id
    return by_participant


def _check_classification(policy: BidsExportPolicy, *, pseudonymise: bool) -> None:
    """Refuse a privacy classification that contradicts how subjects are labelled.

    Parameters
    ----------
    policy : BidsExportPolicy
        The export policy.
    pseudonymise : bool
        Whether subject identifiers are pseudonyms.

    Raises
    ------
    ValueError
        When an identified export is not classified as identified personal data, or a
        pseudonymised one is.
    """
    identified = policy.classification is ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED
    if identified == pseudonymise:
        raise ValueError(
            f"Classification {policy.classification.value!r} contradicts "
            f"{'pseudonymised' if pseudonymise else 'identified'} subject labels."
        )


def _write_tsv(path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    """Write a tab-separated table, with ``n/a`` for every empty cell.

    Parameters
    ----------
    path : Path
        The file to write.
    header : Sequence[str]
        Column names.
    rows : Sequence[Sequence[Any]]
        Row values.
    """
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow(
                ["n/a" if (cell is None or str(cell).strip() == "") else str(cell) for cell in row]
            )


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write an indented JSON document with a trailing newline.

    Parameters
    ----------
    path : Path
        The file to write.
    payload : Mapping[str, Any]
        The document.
    """
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _check_destination(output_dir: Path, *, allow_replace: bool) -> None:
    """Refuse a destination that is not an empty or replaceable BIDS directory.

    Parameters
    ----------
    output_dir : Path
        The resolved destination.
    allow_replace : bool
        Whether an existing BIDS dataset may be replaced.

    Raises
    ------
    FileExistsError
        When the destination is a file, is non-empty without permission to replace, or is
        a non-empty directory that is not a BIDS dataset.
    """
    if not output_dir.exists():
        return
    if not output_dir.is_dir():
        raise FileExistsError(f"Export destination {output_dir} exists and is not a directory.")
    if not any(output_dir.iterdir()):
        return
    if not allow_replace:
        raise FileExistsError(f"Export destination {output_dir} already exists and is non-empty.")
    if not (output_dir / "dataset_description.json").is_file():
        raise FileExistsError(f"Refusing to replace non-BIDS non-empty directory {output_dir}.")


def _write_dataset_header(
    staging_dir: Path, policy: BidsExportPolicy, extra_bidsignore: Sequence[str]
) -> list[str]:
    """Write ``dataset_description.json``, ``README`` and, when asked, ``.bidsignore``.

    Parameters
    ----------
    staging_dir : Path
        The staging dataset root.
    policy : BidsExportPolicy
        The export policy.
    extra_bidsignore : Sequence[str]
        Patterns for ``.bidsignore``; none means no file.

    Returns
    -------
    list[str]
        The created paths relative to the root.
    """
    _write_json(
        staging_dir / "dataset_description.json",
        {
            "Name": policy.study_name,
            "BIDSVersion": BIDS_SPEC_VERSION,
            "DatasetType": "raw",
            "License": policy.license_id,
            "Authors": list(policy.authors),
            "GeneratedBy": [{"Name": "Fluctara", "Version": "bids-eeg-exporter-1.9.0"}],
        },
    )
    (staging_dir / "README").write_text(
        f"{policy.study_name}\n"
        f"{'=' * len(policy.study_name)}\n\n"
        f"Exported in Brain Imaging Data Structure (BIDS) Specification v{BIDS_SPEC_VERSION} "
        "format by Fluctara. Primary electroencephalography recordings are stored in "
        "BrainVision Core Data Format 1.0 (IEEE_FLOAT_32 microvolts) alongside JSON sidecars "
        "and TSV channel/event annotations. Strongly-typed companion telemetry resides in "
        "derivatives/fluctara-telemetry/.\n\n"
        f"Privacy classification (GDPR/nDSG): {policy.classification.value}. "
        "Participants without active research export consent are excluded prior to staging.\n",
        encoding="utf-8",
    )
    created = ["dataset_description.json", "README"]
    patterns = [item.strip() for item in extra_bidsignore if item.strip()]
    if patterns:
        (staging_dir / ".bidsignore").write_text("\n".join(patterns) + "\n", encoding="utf-8")
        created.append(".bidsignore")
    return created


def _write_recording(staging_dir: Path, sub_id: str, rec: BidsEegRecording) -> list[str]:
    """Write one recording: BrainVision files, sidecar, channels and events.

    Parameters
    ----------
    staging_dir : Path
        The staging dataset root.
    sub_id : str
        The recording's BIDS subject identifier.
    rec : BidsEegRecording
        The recording.

    Returns
    -------
    list[str]
        The created paths relative to the root.
    """
    parts = [sub_id]
    eeg_dir = staging_dir / sub_id
    if rec.session_label is not None:
        parts.append(f"ses-{rec.session_label}")
        eeg_dir = eeg_dir / f"ses-{rec.session_label}"
    parts.append(f"task-{rec.task_name}")
    if rec.run_label is not None:
        parts.append(f"run-{rec.run_label}")
    eeg_dir = eeg_dir / "eeg"
    eeg_dir.mkdir(parents=True, exist_ok=True)
    stem = "_".join(parts)

    written = list(
        write_brainvision_eeg(
            eeg_dir,
            stem,
            channels=rec.channels,
            samples_uv=rec.samples_uv,
            sampling_frequency_hz=rec.sampling_frequency_hz,
            events=rec.events,
        )
    )
    sidecar: dict[str, Any] = {
        "TaskName": rec.task_name,
        "SamplingFrequency": rec.sampling_frequency_hz,
        "PowerLineFrequency": int(rec.power_line_frequency_hz),
        "EEGReference": rec.eeg_reference,
        "RecordingType": "continuous",
        "SoftwareFilters": rec.software_filters,
        "Manufacturer": rec.manufacturer,
        "EEGChannelCount": sum(1 for c in rec.channels if c.channel_type == "EEG"),
    }
    for extra_key, extra_val in rec.extra_sidecar_metadata.items():
        sidecar.setdefault(extra_key, extra_val)
    eeg_json = eeg_dir / f"{stem}_eeg.json"
    _write_json(eeg_json, sidecar)
    written.append(eeg_json)

    channels_tsv = eeg_dir / f"{stem}_channels.tsv"
    _write_tsv(
        channels_tsv,
        ("name", "type", "units", "sampling_frequency", "status"),
        [
            (c.name, c.channel_type, c.units, f"{c.sampling_frequency_hz:.3f}", c.status)
            for c in rec.channels
        ],
    )
    written.append(channels_tsv)

    events_tsv = eeg_dir / f"{stem}_events.tsv"
    _write_tsv(
        events_tsv,
        ("onset", "duration", "trial_type", "value"),
        [
            (f"{e.onset_s:.6f}", f"{e.duration_s:.6f}", e.trial_type, e.value)
            for e in sorted(rec.events, key=lambda e: e.onset_s)
        ],
    )
    written.append(events_tsv)

    events_json = eeg_dir / f"{stem}_events.json"
    _write_json(
        events_json, {"value": {"Description": "Optional event parameter or stimulus tag."}}
    )
    written.append(events_json)
    return [path.relative_to(staging_dir).as_posix() for path in written]


def _write_participants(
    staging_dir: Path,
    subjects: Mapping[str, str],
    policy: BidsExportPolicy,
    participant_ages: Mapping[str, str] | None,
) -> list[str]:
    """Write ``participants.tsv`` and its ``participants.json`` sidecar.

    Parameters
    ----------
    staging_dir : Path
        The staging dataset root.
    subjects : Mapping[str, str]
        Subject identifier by raw participant id.
    policy : BidsExportPolicy
        The export policy, for the classification column.
    participant_ages : Mapping[str, str] | None
        Age by raw participant id; ``None`` leaves the column out.

    Returns
    -------
    list[str]
        The created paths relative to the root.
    """
    header: tuple[str, ...] = ("participant_id", "consent_status", "privacy_classification")
    if participant_ages is not None:
        header = ("participant_id", "age", "consent_status", "privacy_classification")
    rows: list[tuple[str, ...]] = []
    for raw_id, sub_id in sorted(subjects.items(), key=lambda item: item[1]):
        status = ("active_research_export", policy.classification.value)
        if participant_ages is not None:
            rows.append((sub_id, participant_ages.get(raw_id, "n/a") or "n/a", *status))
        else:
            rows.append((sub_id, *status))
    _write_tsv(staging_dir / "participants.tsv", header, rows)
    sidecar: dict[str, dict[str, str]] = {
        "participant_id": {"Description": "BIDS subject label."},
        "consent_status": {"Description": "Verified active research export consent state."},
        "privacy_classification": {
            "Description": "GDPR/nDSG legal classification of the exported records."
        },
    }
    if participant_ages is not None:
        sidecar["age"] = {"Description": "Participant age in years.", "Units": "years"}
    _write_json(staging_dir / "participants.json", sidecar)
    return ["participants.tsv", "participants.json"]


def _publish(staging_dir: Path, output_dir: Path) -> None:
    """Move the validated staging directory into place, restoring the old one on failure.

    Parameters
    ----------
    staging_dir : Path
        The validated staging dataset.
    output_dir : Path
        The destination; an existing dataset there is replaced.
    """
    backup_dir: Path | None = None
    if output_dir.exists():
        backup_dir = Path(tempfile.mkdtemp(prefix=".bids-backup-", dir=output_dir.parent))
        backup_dir.rmdir()
        output_dir.rename(backup_dir)
    try:
        staging_dir.rename(output_dir)
    except Exception:
        if backup_dir is not None and not output_dir.exists():
            backup_dir.rename(output_dir)
        raise
    if backup_dir is not None:
        shutil.rmtree(backup_dir, ignore_errors=True)


def export_bids_eeg_dataset(
    recordings: Sequence[BidsEegRecording],
    output_dir: Path,
    *,
    policy: BidsExportPolicy,
    consent_checker: Callable[[str], bool],
    telemetry_format: str = "jsonl",
    allow_replace: bool = True,
    pseudonymise_subjects: bool = True,
    participant_ages: Mapping[str, str] | None = None,
    extra_bidsignore: Sequence[str] = (),
    require_official_validator: bool = False,
    official_validator_bin: str | None = None,
) -> BidsExportManifest:
    """Export consented EEG recordings as a validated BIDS-EEG v1.9.0 dataset.

    Every file is staged in a fresh sibling directory, validated fail-closed (BIDS rules,
    personal-data scan, and the official ``bids-validator`` when installed or required),
    and only then moved into ``output_dir``. Files of a participant who has since withdrawn
    never survive a repeat export to the same destination.

    Parameters
    ----------
    recordings : Sequence[BidsEegRecording]
        Candidate recordings.
    output_dir : Path
        Destination directory.
    policy : BidsExportPolicy
        Dataset name, licence, authors and privacy classification.
    consent_checker : Callable[[str], bool]
        True when a raw participant id holds active research export consent.
    telemetry_format : str
        ``"jsonl"``, ``"parquet"`` or ``"hdf5"`` companion telemetry.
    allow_replace : bool
        Whether an existing BIDS dataset at the destination may be replaced.
    pseudonymise_subjects : bool
        Pseudonymous subject labels; False exports identified labels and requires the
        ``PERSONAL_DATA_IDENTIFIED`` classification.
    participant_ages : Mapping[str, str] | None
        Age by raw participant id, written as a column when given.
    extra_bidsignore : Sequence[str]
        Patterns written to ``.bidsignore``.
    require_official_validator : bool
        Fail closed when no official ``bids-validator`` is available.
    official_validator_bin : str | None
        Explicit ``bids-validator`` executable.

    Returns
    -------
    BidsExportManifest
        The exported subjects, the number of excluded recordings, the files, the telemetry
        file and the validation report.

    Raises
    ------
    ResearchConsentError
        When no recording holds consent.
    ValueError
        When the classification contradicts the labelling, or two participants would share
        one subject identifier.
    FileExistsError
        When the destination cannot be replaced.
    BidsValidationError
        When the staged dataset fails validation; nothing is published.
    """
    _check_classification(policy, pseudonymise=pseudonymise_subjects)
    consented = [rec for rec in recordings if consent_checker(rec.participant_id)]
    excluded_count = len(recordings) - len(consented)
    if not consented:
        raise ResearchConsentError("No recordings hold active research export consent.")
    subjects = _subject_ids(consented, pseudonymise=pseudonymise_subjects)

    output_dir = output_dir.resolve()
    _check_destination(output_dir, allow_replace=allow_replace)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=".bids-staging-", dir=output_dir.parent))
    try:
        created = _write_dataset_header(staging_dir, policy, extra_bidsignore)
        for rec in consented:
            created.extend(_write_recording(staging_dir, subjects[rec.participant_id], rec))
        created.extend(_write_participants(staging_dir, subjects, policy, participant_ages))
        telemetry_fmt, telemetry_files = write_telemetry_companion(
            staging_dir,
            [(subjects[rec.participant_id], rec) for rec in consented],
            telemetry_format,
        )
        created.extend(telemetry_files)

        validation = validate_bids_eeg_dataset(
            staging_dir,
            forbidden_raw_ids=(
                tuple(rec.participant_id for rec in recordings) if pseudonymise_subjects else ()
            ),
            require_official_validator=require_official_validator,
            official_validator_bin=official_validator_bin,
        )
        if not validation.valid:
            issues = "; ".join((*validation.errors, *validation.pii_findings))
            raise BidsValidationError(
                f"Staged BIDS-EEG export failed validation: {issues}", report=validation
            )
        _publish(staging_dir, output_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return BidsExportManifest(
        bids_version=BIDS_SPEC_VERSION,
        classification=policy.classification,
        exported_subjects=tuple(sorted(set(subjects.values()))),
        excluded_without_consent=excluded_count,
        files=tuple(sorted(set(created))),
        telemetry_format=telemetry_fmt,
        telemetry_path=telemetry_files[-1],
        validation=validation,
    )
