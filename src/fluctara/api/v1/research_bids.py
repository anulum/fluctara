# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multimodal BIDS Research Export API
"""Multimodal BIDS v1.11.1 research export endpoint (EEG, physio, eye-tracking, HED).

Authorisation and custody
-------------------------
``POST /api/v1/research/bids-export`` requires an authenticated bearer token via
:func:`fluctara.api.v1.deps.get_current_user_id`, an active ``PUR-BIOMETRIC``
privacy choice via :func:`fluctara.api.v1.privacy.require_biometric_choice`, and
settles one durable export unit via
:func:`fluctara.api.v1.export_accounting.charges_export_unit` only when the
archive is delivered.

The BIDS dataset is staged inside an ephemeral temporary directory, validated
fail closed across BIDS v1.11.1 rules (canonical ``run`` before ``recording``
entity ordering, eye-tracking ``*_physio.tsv.gz`` with ``PhysioType: "eyetrack"``
and required ``timestamp``/``x_coordinate``/``y_coordinate`` columns), HED v8.3.0
event annotations, and personal-data scans (including gzipped ``*_physio.tsv.gz``
files), archived deterministically in memory as a ZIP stream, and deleted
immediately before responding so zero dataset residue remains on the server.
"""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.research.bids_export import export_bids_multimodal_dataset
from fluctara.research.bids_model import (
    BidsChannelSpec,
    BidsEegRecording,
    BidsEventRecord,
    BidsExportPolicy,
    BidsValidationError,
    ExportPrivacyClassification,
    ResearchConsentError,
)
from fluctara.research.bids_multimodal import (
    BidsEyetrackColumnSpec,
    BidsEyetrackRecording,
    BidsPhysioChannelSpec,
    BidsPhysioRecording,
    BidsStimulusPresentation,
    RecordedEye,
    SampleCoordinateSystem,
    ScreenOriginCorner,
)

router = APIRouter()

_ARCHIVE_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ZIP_FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


class BidsExportRouteRefusal(ValueError):
    """Caller-safe refusal raised when a multimodal BIDS export request is rejected."""


class BidsChannelPayload(BaseModel):
    """JSON descriptor for one EEG channel in a multimodal BIDS export request."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    channel_type: str = "EEG"
    units: str = "uV"
    sampling_frequency_hz: float = 250.0
    status: str = "good"


class BidsEventPayload(BaseModel):
    """JSON descriptor for one timed event row with optional HED v8.3.0 annotation."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    onset_s: float
    duration_s: float
    trial_type: str
    value: str = "n/a"
    hed: str | None = None


class BidsEegRecordingPayload(BaseModel):
    """JSON payload for one continuous BrainVision EEG recording."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    channels: list[BidsChannelPayload]
    samples_uv: list[list[float]]
    events: list[BidsEventPayload] = Field(default_factory=list)
    power_line_frequency_hz: float = 50.0
    eeg_reference: str = "CMS/DRL"
    manufacturer: str = "Fluctara"
    software_filters: str | dict[str, Any] = "n/a"
    session_label: str | None = None
    run_label: str | None = None
    extra_sidecar_metadata: dict[str, Any] = Field(default_factory=dict)
    trial_type_hed: dict[str, str] = Field(default_factory=dict)


class BidsPhysioColumnPayload(BaseModel):
    """JSON descriptor for one continuous physiological channel."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    units: str
    description: str = ""


class BidsPhysioRecordingPayload(BaseModel):
    """JSON payload for one BIDS ``*_physio.tsv.gz`` physiological recording."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    columns: list[BidsPhysioColumnPayload]
    samples: list[list[float]]
    start_time_s: float = 0.0
    recording_label: str | None = None
    modality_dir: Literal["eeg", "beh"] = "eeg"
    manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    extra_sidecar_metadata: dict[str, Any] = Field(default_factory=dict)


class BidsStimulusPresentationPayload(BaseModel):
    """JSON payload for BIDS v1.11.1 ``StimulusPresentation`` metadata."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    screen_distance_m: float | tuple[float, float, float] = 0.60
    screen_origin: tuple[ScreenOriginCorner, ScreenOriginCorner] = ("top", "left")
    screen_resolution_px: tuple[int, int] = (1920, 1080)
    screen_size_m: tuple[float, float] = (0.527, 0.296)


class BidsEyetrackColumnPayload(BaseModel):
    """JSON descriptor for one BIDS v1.11.1 continuous eye-tracking column."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    units: str
    description: str = ""


class BidsEyetrackRecordingPayload(BaseModel):
    """JSON payload for one BIDS v1.11.1 eye-tracking ``*_physio.tsv.gz`` recording."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    columns: list[BidsEyetrackColumnPayload]
    samples: list[list[float | None]]
    start_time_s: float = 0.0
    recording_label: str = "eye1"
    modality_dir: Literal["beh", "eeg"] = "beh"
    recorded_eye: RecordedEye = RecordedEye.CYCLOPEAN
    sample_coordinate_system: SampleCoordinateSystem = SampleCoordinateSystem.EYE_IN_HEAD
    stimulus_presentation: BidsStimulusPresentationPayload | None = None
    eye_tracking_method: str = "P-CR"
    manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    events: list[BidsEventPayload] = Field(default_factory=list)
    trial_type_hed: dict[str, str] = Field(default_factory=dict)
    extra_sidecar_metadata: dict[str, Any] = Field(default_factory=dict)


class MultimodalBidsExportRequest(BaseModel):
    """Request body for ``POST /api/v1/research/bids-export``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    study_name: str
    classification: ExportPrivacyClassification = (
        ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
    )
    license_id: str = "AGPL-3.0-or-later"
    authors: list[str] = Field(
        default_factory=lambda: ["Fluctara Research Export", "Fluctara Study Investigators"]
    )
    hed_version: str | None = None
    bids_version: str | None = None
    pseudonymise_subjects: bool = True
    consented_participant_ids: list[str] = Field(default_factory=list)
    participant_ages: dict[str, str] | None = None
    eeg_recordings: list[BidsEegRecordingPayload] = Field(default_factory=list)
    physio_recordings: list[BidsPhysioRecordingPayload] = Field(default_factory=list)
    eyetrack_recordings: list[BidsEyetrackRecordingPayload] = Field(default_factory=list)
    telemetry_format: Literal["jsonl", "parquet", "hdf5"] = "jsonl"


def _archive_filename(study_name: str) -> str:
    """Build a header-safe ASCII ZIP filename from ``study_name``."""
    slug = _ARCHIVE_SLUG_RE.sub("-", study_name.lower()).strip("-")
    return f"{slug or 'fluctara-bids'}-bids.zip"


def _build_policy(req: MultimodalBidsExportRequest) -> BidsExportPolicy:
    """Convert request metadata into a validated :class:`BidsExportPolicy`."""
    try:
        return BidsExportPolicy(
            study_name=req.study_name,
            classification=req.classification,
            license_id=req.license_id,
            authors=tuple(req.authors),
            hed_version=req.hed_version,
            bids_version=req.bids_version,
        )
    except ValueError as exc:
        raise BidsExportRouteRefusal("Invalid BIDS export policy parameters.") from exc


def _build_eeg_recordings(req: MultimodalBidsExportRequest) -> tuple[BidsEegRecording, ...]:
    """Convert request EEG payloads into validated :class:`BidsEegRecording` records."""
    records: list[BidsEegRecording] = []
    try:
        for item in req.eeg_recordings:
            records.append(
                BidsEegRecording(
                    participant_id=item.participant_id,
                    task_name=item.task_name,
                    sampling_frequency_hz=item.sampling_frequency_hz,
                    channels=tuple(
                        BidsChannelSpec(
                            name=ch.name,
                            channel_type=ch.channel_type,
                            units=ch.units,
                            sampling_frequency_hz=ch.sampling_frequency_hz,
                            status=ch.status,
                        )
                        for ch in item.channels
                    ),
                    samples_uv=tuple(tuple(row) for row in item.samples_uv),
                    events=tuple(
                        BidsEventRecord(
                            onset_s=ev.onset_s,
                            duration_s=ev.duration_s,
                            trial_type=ev.trial_type,
                            value=ev.value,
                            hed=ev.hed,
                        )
                        for ev in item.events
                    ),
                    power_line_frequency_hz=item.power_line_frequency_hz,
                    eeg_reference=item.eeg_reference,
                    manufacturer=item.manufacturer,
                    software_filters=item.software_filters,
                    session_label=item.session_label,
                    run_label=item.run_label,
                    extra_sidecar_metadata=dict(item.extra_sidecar_metadata),
                    trial_type_hed=dict(item.trial_type_hed),
                )
            )
    except ValueError as exc:
        raise BidsExportRouteRefusal("Invalid EEG recording specification.") from exc
    return tuple(records)


def _build_physio_recordings(req: MultimodalBidsExportRequest) -> tuple[BidsPhysioRecording, ...]:
    """Convert request physio payloads into validated :class:`BidsPhysioRecording` records."""
    records: list[BidsPhysioRecording] = []
    try:
        for item in req.physio_recordings:
            records.append(
                BidsPhysioRecording(
                    participant_id=item.participant_id,
                    task_name=item.task_name,
                    sampling_frequency_hz=item.sampling_frequency_hz,
                    columns=tuple(
                        BidsPhysioChannelSpec(
                            name=col.name,
                            units=col.units,
                            description=col.description,
                        )
                        for col in item.columns
                    ),
                    samples=tuple(tuple(row) for row in item.samples),
                    start_time_s=item.start_time_s,
                    recording_label=item.recording_label,
                    modality_dir=item.modality_dir,
                    manufacturer=item.manufacturer,
                    session_label=item.session_label,
                    acquisition_label=item.acquisition_label,
                    run_label=item.run_label,
                    extra_sidecar_metadata=dict(item.extra_sidecar_metadata),
                )
            )
    except ValueError as exc:
        raise BidsExportRouteRefusal("Invalid physiological recording specification.") from exc
    return tuple(records)


def _build_eyetrack_recordings(
    req: MultimodalBidsExportRequest,
) -> tuple[BidsEyetrackRecording, ...]:
    """Convert eye-tracking payloads into validated :class:`BidsEyetrackRecording` items."""
    records: list[BidsEyetrackRecording] = []
    try:
        for item in req.eyetrack_recordings:
            stim_pres = (
                BidsStimulusPresentation(
                    screen_distance_m=item.stimulus_presentation.screen_distance_m,
                    screen_origin=item.stimulus_presentation.screen_origin,
                    screen_resolution_px=item.stimulus_presentation.screen_resolution_px,
                    screen_size_m=item.stimulus_presentation.screen_size_m,
                )
                if item.stimulus_presentation is not None
                else None
            )
            records.append(
                BidsEyetrackRecording(
                    participant_id=item.participant_id,
                    task_name=item.task_name,
                    sampling_frequency_hz=item.sampling_frequency_hz,
                    columns=tuple(
                        BidsEyetrackColumnSpec(
                            name=col.name,
                            units=col.units,
                            description=col.description,
                        )
                        for col in item.columns
                    ),
                    samples=tuple(tuple(row) for row in item.samples),
                    start_time_s=item.start_time_s,
                    recording_label=item.recording_label,
                    modality_dir=item.modality_dir,
                    recorded_eye=item.recorded_eye,
                    sample_coordinate_system=item.sample_coordinate_system,
                    stimulus_presentation=stim_pres,
                    eye_tracking_method=item.eye_tracking_method,
                    manufacturer=item.manufacturer,
                    session_label=item.session_label,
                    acquisition_label=item.acquisition_label,
                    run_label=item.run_label,
                    events=tuple(
                        BidsEventRecord(
                            onset_s=ev.onset_s,
                            duration_s=ev.duration_s,
                            trial_type=ev.trial_type,
                            value=ev.value,
                            hed=ev.hed,
                        )
                        for ev in item.events
                    ),
                    trial_type_hed=dict(item.trial_type_hed),
                    extra_sidecar_metadata=dict(item.extra_sidecar_metadata),
                )
            )
    except ValueError as exc:
        raise BidsExportRouteRefusal("Invalid eye-tracking recording specification.") from exc
    return tuple(records)


def _zip_directory(dataset_dir: Path) -> bytes:
    """Package every file under ``dataset_dir`` into a deterministic in-memory ZIP archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(p for p in dataset_dir.rglob("*") if p.is_file()):
            rel = file_path.relative_to(dataset_dir).as_posix()
            info = zipfile.ZipInfo(filename=rel, date_time=_ZIP_FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, file_path.read_bytes())
    return buffer.getvalue()


@router.post("/bids-export")
@charges_export_unit("/api/v1/research/bids-export")
def export_multimodal_bids(
    req: MultimodalBidsExportRequest,
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Export consented EEG, physiological, and eye-tracking recordings as a BIDS v1.11.1 ZIP.

    Parameters
    ----------
    req : MultimodalBidsExportRequest
        Structured multimodal recordings, active consent roster, and BIDS export policy.
    user_id : str
        Authenticated account identifier injected from the bearer token.

    Returns
    -------
    Response
        ``application/zip`` archive containing the validated BIDS v1.11.1 dataset,
        with ``X-Fluctara-Bids-Version``, ``X-Fluctara-Exported-Subjects``, and
        ``X-Fluctara-Excluded-Without-Consent`` summary headers.

    Raises
    ------
    HTTPException
        ``403`` when ``PUR-BIOMETRIC`` has not been granted; ``400`` with a
        caller-safe refusal sentence when policy, recording shapes, HED
        annotations, consent roster, or staged BIDS/personal-data checks fail.
    """
    require_biometric_choice(user_id)
    try:
        policy = _build_policy(req)
        eeg_recordings = _build_eeg_recordings(req)
        physio_recordings = _build_physio_recordings(req)
        eyetrack_recordings = _build_eyetrack_recordings(req)
    except BidsExportRouteRefusal as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    consented = set(req.consented_participant_ids)
    with tempfile.TemporaryDirectory(prefix="fluctara-bids-route-") as tmp_root:
        output_dir = Path(tmp_root) / "dataset"
        try:
            manifest = export_bids_multimodal_dataset(
                output_dir,
                policy=policy,
                consent_checker=lambda pid: pid in consented,
                eeg_recordings=eeg_recordings,
                physio_recordings=physio_recordings,
                eyetrack_recordings=eyetrack_recordings,
                telemetry_format=req.telemetry_format,
                pseudonymise_subjects=req.pseudonymise_subjects,
                participant_ages=req.participant_ages,
            )
        except ResearchConsentError as exc:
            raise HTTPException(
                status_code=400,
                detail="No submitted recordings hold active research export consent.",
            ) from exc
        except BidsValidationError as exc:
            raise HTTPException(
                status_code=400,
                detail="Staged multimodal BIDS dataset failed schema or personal-data validation.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Multimodal BIDS export parameters are inconsistent or invalid.",
            ) from exc
        archive_bytes = _zip_directory(output_dir)

    return Response(
        content=archive_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{_archive_filename(req.study_name)}"',
            "X-Fluctara-Bids-Version": manifest.bids_version,
            "X-Fluctara-Exported-Subjects": str(len(manifest.exported_subjects)),
            "X-Fluctara-Excluded-Without-Consent": str(manifest.excluded_without_consent),
        },
    )
