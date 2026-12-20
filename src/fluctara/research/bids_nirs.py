# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-NIRS v1.9.0 Export
"""Standalone BIDS-NIRS v1.9.0 exporter for optical fNIRS and HD-DOT recordings.

Exports consented SNIRF v1.1 recordings into a validated BIDS-NIRS v1.9.0 tree:

- Run-scoped files (``sub < ses < task < acq < run``): ``*_nirs.snirf``,
  ``*_nirs.json``, ``*_channels.tsv``, and ``*_events.tsv``.
- Probe-scoped files (``sub < ses < acq``; no ``task-`` or ``run-`` per
  ``bids-specification`` ``src/schema/rules/files/raw/channels.yaml``):
  ``*_optodes.tsv`` and ``*_coordsystem.json``.

Includes HMAC-SHA256 subject pseudonymisation, active research export consent
enforcement, and fail-closed personal-data scanning across both text files and
HDF5 ``/nirs/metaDataTags``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from fluctara.devices.optical.snirf_reader import SnirfRecording, write_snirf
from fluctara.research.bids_export import (
    identified_bids_subject_id,
    pseudonymise_bids_subject_id,
)
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
    LABEL_PATTERN,
    BidsEventRecord,
    BidsExportManifest,
    BidsExportPolicy,
    BidsValidationError,
    ExportPrivacyClassification,
    ResearchConsentError,
)
from fluctara.research.bids_nirs_validation import (
    REQUIRED_OPTODE_COLS,
    VALID_BIDS_NIRS_COORDINATE_UNITS,
    validate_bids_nirs_dataset,
)

__all__ = [
    "VALID_BIDS_NIRS_COORDINATE_UNITS",
    "BidsNirsRecording",
    "export_bids_nirs_dataset",
    "validate_bids_nirs_dataset",
]

_DEFAULT_OTHER_COORDINATE_DESCRIPTION = (
    "Probe-local three-dimensional optode geometry in the recording cap frame."
)


@dataclass(frozen=True)
class BidsNirsRecording:
    """One participant's optical fNIRS recording ready for BIDS-NIRS v1.9.0 export.

    Attributes
    ----------
    participant_id : str
        Internal participant identifier (pseudonymised before write unless identified).
    task_name : str
        Alphanumeric BIDS task label.
    sampling_frequency_hz : float
        Nominal optical acquisition sampling rate in hertz.
    snirf : SnirfRecording
        Validated SNIRF v1.1 optical recording payload.
    manufacturer : str
        Optical device manufacturer label.
    cap_manufacturer : str
        Optode cap manufacturer label.
    session_label : str | None
        Optional alphanumeric BIDS session label.
    acquisition_label : str | None
        Optional alphanumeric BIDS ``acq-`` label distinguishing distinct probe
        geometries within the same subject/session.
    run_label : str | None
        Optional alphanumeric BIDS run label.
    events : tuple[BidsEventRecord, ...]
        Optional experimental event rows written to ``*_events.tsv``.
    coordinate_system : str
        BIDS ``NIRSCoordinateSystem`` label (default ``"Other"``).
    coordinate_units : str
        Case-sensitive BIDS ``NIRSCoordinateUnits`` label (``"m"``, ``"cm"``, or
        ``"mm"``); must match ``snirf.metadata_tags["LengthUnit"]``.
    coordinate_system_description : str | None
        Optional description written to ``NIRSCoordinateSystemDescription``
        (populated automatically when ``coordinate_system == "Other"``).
    extra_sidecar_metadata : dict[str, Any]
        Optional extra JSON keys merged into ``*_nirs.json`` (scanned for PII).
    """

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    snirf: SnirfRecording
    manufacturer: str = "Fluctara"
    cap_manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    events: tuple[BidsEventRecord, ...] = ()
    coordinate_system: str = "Other"
    coordinate_units: str = "mm"
    coordinate_system_description: str | None = None
    extra_sidecar_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate BIDS-NIRS entity labels, sampling frequency, and coordinate units."""
        if not self.participant_id.strip():
            raise ValueError("participant_id must be non-empty.")
        if not LABEL_PATTERN.match(self.task_name):
            raise ValueError("BIDS task_name must be strictly alphanumeric.")
        if self.session_label is not None and not LABEL_PATTERN.match(self.session_label):
            raise ValueError("BIDS session_label must be strictly alphanumeric.")
        if self.acquisition_label is not None and not LABEL_PATTERN.match(self.acquisition_label):
            raise ValueError("BIDS acquisition_label must be strictly alphanumeric.")
        if self.run_label is not None and not LABEL_PATTERN.match(self.run_label):
            raise ValueError("BIDS run_label must be strictly alphanumeric.")
        if not math.isfinite(self.sampling_frequency_hz) or self.sampling_frequency_hz <= 0.0:
            raise ValueError("sampling_frequency_hz must be positive and finite.")
        if not self.coordinate_system.strip():
            raise ValueError("coordinate_system must be non-empty.")
        if self.coordinate_units not in VALID_BIDS_NIRS_COORDINATE_UNITS:
            raise ValueError(
                f"coordinate_units {self.coordinate_units!r} must be one of "
                f"{sorted(VALID_BIDS_NIRS_COORDINATE_UNITS)} (case-sensitive)."
            )
        snirf_len_unit = self.snirf.metadata_tags["LengthUnit"].strip()
        if snirf_len_unit != self.coordinate_units:
            raise ValueError(
                f"SNIRF LengthUnit {snirf_len_unit!r} does not match BIDS "
                f"coordinate_units {self.coordinate_units!r}."
            )


def _format_tsv(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Format a tab-separated document with ``n/a`` for blank cells."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter="\t", lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(
            ["n/a" if (cell is None or str(cell).strip() == "") else str(cell) for cell in row]
        )
    return buf.getvalue()


def _write_tsv(path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    """Write a tab-separated file with ``n/a`` for blank cells."""
    path.write_text(_format_tsv(header, rows), encoding="utf-8")


def _format_json(payload: Mapping[str, Any]) -> str:
    """Format an indented JSON document with a trailing newline."""
    return json.dumps(payload, indent=2) + "\n"


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write an indented JSON document with a trailing newline."""
    path.write_text(_format_json(payload), encoding="utf-8")


def _write_shared_probe_file(path: Path, content: str) -> None:
    """Write a probe-scoped file, reusing if identical or refusing conflicting geometry."""
    if path.is_file():
        if path.read_text(encoding="utf-8") != content:
            raise ValueError(
                f"Conflicting probe geometry or coordinate metadata for '{path.name}' within "
                "the same subject/session/acquisition scope; set distinct acquisition_label values."
            )
        return
    path.write_text(content, encoding="utf-8")


def _subject_map(participant_ids: Sequence[str], *, pseudonymise: bool) -> dict[str, str]:
    """Resolve unique BIDS subject labels, refusing two participants on one label."""
    label_fn = pseudonymise_bids_subject_id if pseudonymise else identified_bids_subject_id
    by_participant: dict[str, str] = {}
    owners: dict[str, str] = {}
    for raw_id in participant_ids:
        if raw_id in by_participant:
            continue
        sub_id = label_fn(raw_id)
        if sub_id in owners:
            raise ValueError(
                f"Participants {owners[sub_id]!r} and {raw_id!r} would both be "
                f"exported as {sub_id}; refusing to merge their recordings."
            )
        owners[sub_id] = raw_id
        by_participant[raw_id] = sub_id
    return by_participant


def _check_destination(output_dir: Path, *, allow_replace: bool) -> None:
    """Refuse a non-empty destination unless replacement of an existing BIDS tree is allowed."""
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


def _write_nirs_recording(staging_dir: Path, sub_id: str, rec: BidsNirsRecording) -> list[str]:
    """Write one participant's BIDS-NIRS files under ``sub-<id>/[ses-<ses>/]nirs/``."""
    nirs_dir = staging_dir / sub_id
    probe_parts = [sub_id]
    run_parts = [sub_id]
    if rec.session_label is not None:
        nirs_dir = nirs_dir / f"ses-{rec.session_label}"
        probe_parts.append(f"ses-{rec.session_label}")
        run_parts.append(f"ses-{rec.session_label}")
    run_parts.append(f"task-{rec.task_name}")
    if rec.acquisition_label is not None:
        probe_parts.append(f"acq-{rec.acquisition_label}")
        run_parts.append(f"acq-{rec.acquisition_label}")
    if rec.run_label is not None:
        run_parts.append(f"run-{rec.run_label}")
    nirs_dir = nirs_dir / "nirs"
    nirs_dir.mkdir(parents=True, exist_ok=True)
    probe_stem = "_".join(probe_parts)
    run_stem = "_".join(run_parts)

    sanitised_tags = dict(rec.snirf.metadata_tags)
    sanitised_tags["SubjectID"] = sub_id
    sanitised_snirf = replace(rec.snirf, metadata_tags=sanitised_tags)
    snirf_path = write_snirf(nirs_dir / f"{run_stem}_nirs.snirf", sanitised_snirf)

    sidecar: dict[str, Any] = {
        "TaskName": rec.task_name,
        "SamplingFrequency": rec.sampling_frequency_hz,
        "NIRSChannelCount": len(rec.snirf.measurement_list),
        "NIRSSourceOptodeCount": len(rec.snirf.source_pos_3d),
        "NIRSDetectorOptodeCount": len(rec.snirf.detector_pos_3d),
        "Manufacturer": rec.manufacturer,
        "CapManufacturer": rec.cap_manufacturer,
    }
    for extra_key, extra_val in rec.extra_sidecar_metadata.items():
        sidecar.setdefault(extra_key, extra_val)
    nirs_json = nirs_dir / f"{run_stem}_nirs.json"
    _write_json(nirs_json, sidecar)

    optodes_tsv = nirs_dir / f"{probe_stem}_optodes.tsv"
    optode_rows: list[tuple[str, str, str, str, str]] = []
    for label, pos in zip(rec.snirf.source_labels, rec.snirf.source_pos_3d, strict=True):
        optode_rows.append((label, "source", f"{pos[0]:.6g}", f"{pos[1]:.6g}", f"{pos[2]:.6g}"))
    for label, pos in zip(rec.snirf.detector_labels, rec.snirf.detector_pos_3d, strict=True):
        optode_rows.append((label, "detector", f"{pos[0]:.6g}", f"{pos[1]:.6g}", f"{pos[2]:.6g}"))
    _write_shared_probe_file(optodes_tsv, _format_tsv(REQUIRED_OPTODE_COLS, optode_rows))

    coords_payload: dict[str, Any] = {
        "NIRSCoordinateSystem": rec.coordinate_system,
        "NIRSCoordinateUnits": rec.coordinate_units,
    }
    if rec.coordinate_system_description is not None:
        coords_payload["NIRSCoordinateSystemDescription"] = rec.coordinate_system_description
    elif rec.coordinate_system == "Other":
        coords_payload["NIRSCoordinateSystemDescription"] = _DEFAULT_OTHER_COORDINATE_DESCRIPTION
    coords_json = nirs_dir / f"{probe_stem}_coordsystem.json"
    _write_shared_probe_file(coords_json, _format_json(coords_payload))

    channels_tsv = nirs_dir / f"{run_stem}_channels.tsv"
    channel_rows: list[tuple[str, str, str, str, str, str, str]] = []
    for ch in rec.snirf.measurement_list:
        src_lbl = rec.snirf.source_labels[ch.source_index - 1]
        det_lbl = rec.snirf.detector_labels[ch.detector_index - 1]
        wl = rec.snirf.wavelengths_nm[ch.wavelength_index - 1]
        channel_rows.append(
            (
                f"{src_lbl}_{det_lbl}_{int(round(wl))}",
                "NIRSCWAMPLITUDE",
                src_lbl,
                det_lbl,
                f"{wl:.3f}",
                "V",
                "good",
            )
        )
    _write_tsv(
        channels_tsv,
        ("name", "type", "source", "detector", "wavelength_nominal", "units", "status"),
        channel_rows,
    )

    events_tsv = nirs_dir / f"{run_stem}_events.tsv"
    event_rows = [
        (f"{ev.onset_s:.6f}", f"{ev.duration_s:.6f}", ev.trial_type, ev.value)
        for ev in sorted(rec.events, key=lambda item: item.onset_s)
    ]
    _write_tsv(events_tsv, ("onset", "duration", "trial_type", "value"), event_rows)

    written = [snirf_path, nirs_json, optodes_tsv, coords_json, channels_tsv, events_tsv]
    return [p.relative_to(staging_dir).as_posix() for p in written]


def export_bids_nirs_dataset(
    recordings: Sequence[BidsNirsRecording],
    output_dir: Path,
    *,
    policy: BidsExportPolicy,
    consent_checker: Callable[[str], bool],
    allow_replace: bool = True,
    pseudonymise_subjects: bool = True,
    participant_ages: Mapping[str, str] | None = None,
) -> BidsExportManifest:
    """Export consented fNIRS recordings as a validated BIDS-NIRS v1.9.0 dataset.

    Parameters
    ----------
    recordings : Sequence[BidsNirsRecording]
        Candidate optical fNIRS recordings.
    output_dir : Path
        Target destination directory.
    policy : BidsExportPolicy
        Dataset name, licence, authors, and GDPR/nDSG privacy classification.
    consent_checker : Callable[[str], bool]
        Returns ``True`` only when a raw participant holds active research export consent.
    allow_replace : bool
        Whether an existing BIDS dataset at ``output_dir`` may be replaced.
    pseudonymise_subjects : bool
        Pseudonymise subjects with HMAC-SHA256; ``False`` requires
        :attr:`ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED`.
    participant_ages : Mapping[str, str] | None
        Optional participant ages by raw identifier.

    Returns
    -------
    BidsExportManifest
        Export manifest with exported subjects, exclusion count, files, and validation report.

    Raises
    ------
    BidsValidationError
        When the staged BIDS-NIRS dataset fails validation; nothing is published.
    Exception
        Near-infrared dataset export failed during preparation or publication.
    ResearchConsentError
        When zero supplied recordings hold active research export consent.
    ValueError
        When privacy classification contradicts subject labelling, subjects collide,
        or conflicting optode geometries share a probe scope.

    Notes
    -----
    ``FileExistsError`` — When ``output_dir`` cannot be safely replaced.
    """
    identified = policy.classification is ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED
    if identified == pseudonymise_subjects:
        raise ValueError(
            f"Classification {policy.classification.value!r} contradicts "
            f"{'pseudonymised' if pseudonymise_subjects else 'identified'} subject labels."
        )
    consented = [rec for rec in recordings if consent_checker(rec.participant_id)]
    excluded_count = len(recordings) - len(consented)
    if not consented:
        raise ResearchConsentError("No optical recordings hold active research export consent.")

    subjects = _subject_map(
        [rec.participant_id for rec in consented],
        pseudonymise=pseudonymise_subjects,
    )
    output_dir = output_dir.resolve()
    _check_destination(output_dir, allow_replace=allow_replace)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=".bids-nirs-staging-", dir=output_dir.parent))
    try:
        _write_json(
            staging_dir / "dataset_description.json",
            {
                "Name": policy.study_name,
                "BIDSVersion": BIDS_SPEC_VERSION,
                "DatasetType": "raw",
                "License": policy.license_id,
                "Authors": list(policy.authors),
                "GeneratedBy": [{"Name": "Fluctara", "Version": "bids-nirs-exporter-1.9.0"}],
            },
        )
        (staging_dir / "README").write_text(
            f"{policy.study_name}\n"
            f"{'=' * len(policy.study_name)}\n\n"
            f"Exported in BIDS-NIRS Specification v{BIDS_SPEC_VERSION} format with SNIRF v1.1 "
            "HDF5 recordings by Fluctara. "
            f"Privacy classification: {policy.classification.value}.\n",
            encoding="utf-8",
        )
        created = ["dataset_description.json", "README"]
        for rec in consented:
            created.extend(_write_nirs_recording(staging_dir, subjects[rec.participant_id], rec))

        header: tuple[str, ...] = ("participant_id", "consent_status", "privacy_classification")
        participants_meta: dict[str, dict[str, str]] = {
            "participant_id": {"Description": "BIDS subject label."},
            "consent_status": {"Description": "Verified active research export consent state."},
            "privacy_classification": {
                "Description": "GDPR/nDSG legal classification of the exported records."
            },
        }
        if participant_ages is not None:
            header = ("participant_id", "age", "consent_status", "privacy_classification")
            participants_meta["age"] = {
                "Description": "Participant age at the time of scanning.",
                "Units": "yr",
            }
        p_rows: list[tuple[str, ...]] = []
        for raw_id, sub_id in sorted(subjects.items(), key=lambda item: item[1]):
            status = ("active_research_export", policy.classification.value)
            if participant_ages is not None:
                p_rows.append((sub_id, participant_ages.get(raw_id, "n/a") or "n/a", *status))
            else:
                p_rows.append((sub_id, *status))
        _write_tsv(staging_dir / "participants.tsv", header, p_rows)
        _write_json(staging_dir / "participants.json", participants_meta)
        created.extend(["participants.tsv", "participants.json"])

        report = validate_bids_nirs_dataset(
            staging_dir,
            forbidden_raw_ids=(
                tuple(rec.participant_id for rec in recordings) if pseudonymise_subjects else ()
            ),
        )
        if not report.valid:
            issues = "; ".join((*report.errors, *report.pii_findings))
            raise BidsValidationError(
                f"Staged BIDS-NIRS export failed validation: {issues}", report=report
            )

        backup_dir: Path | None = None
        if output_dir.exists():
            backup_dir = Path(tempfile.mkdtemp(prefix=".bids-nirs-backup-", dir=output_dir.parent))
            backup_dir.rmdir()
            output_dir.rename(backup_dir)
        staging_dir.rename(output_dir)
        if backup_dir is not None:
            shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    snirf_paths = sorted(p for p in created if p.endswith("_nirs.snirf"))
    return BidsExportManifest(
        bids_version=BIDS_SPEC_VERSION,
        classification=policy.classification,
        exported_subjects=tuple(sorted(set(subjects.values()))),
        excluded_without_consent=excluded_count,
        files=tuple(sorted(set(created))),
        telemetry_format="snirf",
        telemetry_path=snirf_paths[0],
        validation=report,
    )
