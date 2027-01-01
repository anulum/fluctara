# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research archive formats
"""Package authorised research records and remove staged files on success or failure."""

from __future__ import annotations

import csv
import io
import json
import math
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fluctara.clinicalvalidation.research_export_dictionary import write_data_dictionary
from fluctara.clinicalvalidation.research_export_model import (
    DeidentificationLevel,
    ExportConfig,
    ExportFormat,
    ResearchExportRefusal,
    _iso,
    _now,
)
from fluctara.refusals import refusal_detail


def build_archive(
    records: dict[str, list[dict[str, Any]]],
    config: ExportConfig,
    *,
    base_dir: Path | None,
    source_eeg: list[dict[str, Any]],
    withdrawn_ids: set[str],
) -> dict[str, Any]:
    """Stage and package records after selection, withholding and de-identification.

    Parameters
    ----------
    records : dict[str, list[dict[str, Any]]]
        The rows to publish, grouped by table.
    config : ExportConfig
        Options for the requested format and archive.
    base_dir : Path | None
        Parent of the temporary directory, or None for the system default.
    source_eeg : list[dict[str, Any]]
        Corresponding authorised EEG rows for BIDS timing and identity checks.
    withdrawn_ids : set[str]
        Participants whose consent has been withdrawn.

    Returns
    -------
    dict[str, Any]
        The ZIP bytes, relative member names, counts and format information.
    """
    export_name = (
        f"fluctara_research_export_{_now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    )
    if base_dir is not None:
        base_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fluctara-research-export-", dir=base_dir) as workdir:
        export_path = Path(workdir) / export_name
        export_path.mkdir()

        if config.format is ExportFormat.JSON:
            result = _export_json(records, export_path, config)
        elif config.format is ExportFormat.BIDS:
            result = _export_bids(
                records,
                export_path,
                config,
                source_eeg=source_eeg,
                withdrawn_ids=withdrawn_ids,
            )
        else:
            result = _export_csv(records, export_path, config)
            if config.format is ExportFormat.EXCEL:
                result["format"] = ExportFormat.EXCEL.value
                result["excel_backend"] = "csv_fallback"

        if config.include_data_dictionary:
            dictionary_paths = write_data_dictionary(export_path, config.data_types)
            result["files"].extend([str(dictionary_paths["json"]), str(dictionary_paths["csv"])])
            result["data_dictionary"] = dictionary_paths["json"].name
            result["data_dictionary_csv"] = dictionary_paths["csv"].name

        result["archive"] = _archive(export_path, result["files"], compress=config.compress)
        result["files"] = [
            Path(path).relative_to(export_path).as_posix() for path in result["files"]
        ]
    del result["directory"]
    result["archive_name"] = f"{export_name}.zip"
    result["compressed"] = config.compress
    return result


_INVALID_NUMBER = "Export records must contain only finite numbers"


def _record_json(value: object, *, cell: bool) -> str:
    """Encode selected records once, preserving the formatting of each archive format."""
    try:
        if cell:
            return json.dumps(value, sort_keys=True, allow_nan=False)
        return json.dumps(value, indent=2, default=str, allow_nan=False)
    except ValueError as exc:
        raise ResearchExportRefusal(_INVALID_NUMBER) from exc


def _stringify_cell(value: Any) -> str:
    """Encode nested values as JSON and leave null CSV cells empty."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return _record_json(value, cell=True)
    if isinstance(value, float) and not math.isfinite(value):
        raise ResearchExportRefusal(_INVALID_NUMBER)
    return str(value)


def _export_csv(
    data: dict[str, list[dict[str, Any]]],
    export_path: Path,
    config: ExportConfig,
) -> dict[str, Any]:
    """Write the selected tables and optional metadata and return the file summary."""
    files: list[str] = []
    for data_type, records in data.items():
        if not records:
            continue
        field_names = sorted({key for record in records for key in record})
        file_path = export_path / f"{data_type}.csv"
        _contained(export_path, file_path)
        with file_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=field_names, extrasaction="ignore")
            writer.writeheader()
            for record in records:
                writer.writerow({key: _stringify_cell(record.get(key)) for key in field_names})
        files.append(str(file_path))

    if config.include_metadata:
        metadata_path = export_path / "export_metadata.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "export_timestamp": _iso(_now()),
                    "format": ExportFormat.CSV.value,
                    "config": config.delivery_options(),
                    "record_counts": _record_counts(data),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        files.append(str(metadata_path))

    return {
        "format": ExportFormat.CSV.value,
        "directory": str(export_path),
        "files": files,
        "record_counts": _record_counts(data),
    }


def _export_json(
    data: dict[str, list[dict[str, Any]]],
    export_path: Path,
    config: ExportConfig,
) -> dict[str, Any]:
    """Write records and configuration to data.json and return the file summary."""
    file_path = export_path / "data.json"
    file_path.write_text(
        _record_json(
            {
                "export_timestamp": _iso(_now()),
                "format": ExportFormat.JSON.value,
                "config": config.delivery_options(),
                "data": data,
            },
            cell=False,
        ),
        encoding="utf-8",
    )
    return {
        "format": ExportFormat.JSON.value,
        "directory": str(export_path),
        "files": [str(file_path)],
        "record_counts": _record_counts(data),
    }


def _export_bids(
    data: dict[str, list[dict[str, Any]]],
    export_path: Path,
    config: ExportConfig,
    *,
    source_eeg: list[dict[str, Any]],
    withdrawn_ids: set[str],
) -> dict[str, Any]:
    """Export EEG rows as a validated BIDS-EEG v1.9.0 dataset, or write a dataset shell.

    Only the selected, consented EEG rows arrive in ``source_eeg``. These supply
    identity, session grouping and sample times. Published values come from
    ``data``. Without EEG rows only the description and participants are written.

    Parameters
    ----------
    data : dict[str, list[dict[str, Any]]]
        Fields supplied for the record.
    export_path : Path
        Destination of the BIDS dataset.
    config : ExportConfig
        Configuration for this run.
    source_eeg : list[dict[str, Any]]
        Consented EEG rows in the same order as the published rows.
    withdrawn_ids : set[str]
        Participants whose records must be excluded from the export.

    Returns
    -------
    dict[str, Any]
        Export outcome and dataset information.

    Raises
    ------
    ResearchExportRefusal
        When the EEG rows cannot become faithful recordings, two participants would
        share a subject label, no recording holds consent, or the staged dataset fails
        validation.
    """
    from fluctara.clinicalvalidation.research_export_bids import (
        BidsConversionError,
        bids_recordings_from_rows,
    )
    from fluctara.research.bids_export import export_bids_eeg_dataset
    from fluctara.research.bids_model import (
        BidsExportPolicy,
        ExportPrivacyClassification,
        ResearchConsentError,
    )

    shown_eeg = data.get("eeg", [])
    if shown_eeg:
        identified = config.deidentification_level is DeidentificationLevel.NONE
        policy = BidsExportPolicy(
            study_name=f"Fluctara Research Export {_now().strftime('%Y-%m-%d')}",
            classification=(
                ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED
                if identified
                else ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
            ),
        )
        try:
            recordings, ages = bids_recordings_from_rows(source_eeg, shown_eeg)
            manifest = export_bids_eeg_dataset(
                recordings,
                export_path,
                policy=policy,
                consent_checker=lambda pid: pid.strip() not in withdrawn_ids,
                telemetry_format="jsonl",
                allow_replace=True,
                pseudonymise_subjects=not identified,
                participant_ages=ages or None,
                extra_bidsignore=(
                    ("data_dictionary.json", "data_dictionary.csv")
                    if config.include_data_dictionary
                    else ()
                ),
            )
        except (BidsConversionError, ResearchConsentError) as exc:
            raise ResearchExportRefusal(str(exc)) from exc
        except ValueError as exc:
            # Validator reports can contain file paths and private identifiers.
            raise ResearchExportRefusal(
                refusal_detail(exc, "The EEG dataset failed BIDS validation.")
            ) from exc
        return {
            "format": ExportFormat.BIDS.value,
            "directory": str(export_path),
            "files": [str(export_path / rel) for rel in manifest.files],
            "record_counts": _record_counts(data),
        }

    # Non-EEG (or all-withdrawn EEG) BIDS dataset shell
    files = []
    description_path = export_path / "dataset_description.json"
    description_path.write_text(
        json.dumps(
            {
                "Name": f"Fluctara Research Export {_now().strftime('%Y-%m-%d')}",
                "BIDSVersion": "1.9.0",
                "DatasetType": "raw",
                "License": "AGPL-3.0-or-later",
                "Authors": ["Fluctara Research Export"],
                "GeneratedBy": [{"Name": "Fluctara", "Version": "compat-research-export"}],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    files.append(str(description_path))

    participants = _collect_participants(data)
    if participants:
        participants_path = export_path / "participants.tsv"
        with participants_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(["participant_id", "age"])
            for participant_id, age in participants:
                safe = "".join(ch for ch in participant_id if ch.isascii() and ch.isalnum())
                writer.writerow([f"sub-{safe or '001'}", age or "n/a"])
        files.append(str(participants_path))

    return {
        "format": ExportFormat.BIDS.value,
        "directory": str(export_path),
        "files": files,
        "record_counts": _record_counts(data),
    }


def _archive(export_path: Path, files: list[str], *, compress: bool) -> bytes:
    """Zip the existing ``files`` under their paths below ``export_path``, in memory."""
    buffer = io.BytesIO()
    method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    root = export_path.resolve()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for file_path in files:
            path = _contained(export_path, Path(file_path))
            if not path.exists():
                continue
            archive.write(path, path.relative_to(root).as_posix())
    return buffer.getvalue()


def _contained(export_path: Path, path: Path) -> Path:
    """Return ``path`` resolved if it lies inside ``export_path``, else ``RuntimeError``."""
    resolved = path.resolve()
    if not resolved.is_relative_to(export_path.resolve()):
        raise RuntimeError("research export file outside its directory")
    return resolved


def _record_counts(
    data: dict[str, list[dict[str, Any]]],
) -> dict[str, int]:
    """Count retained records by data type."""
    return {data_type: len(records) for data_type, records in data.items()}


def _collect_participants(
    data: dict[str, list[dict[str, Any]]],
) -> list[tuple[str, Any]]:
    """Pair each participant with the first reported age in ID order."""
    participants: dict[str, Any] = {}
    for records in data.values():
        for record in records:
            participant_id = record.get("participant_id") or record.get("user_id")
            if not participant_id:
                continue
            participants.setdefault(str(participant_id), record.get("age"))
    return sorted(participants.items())
