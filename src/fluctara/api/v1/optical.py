# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optical fNIRS and HD-DOT API Routes
"""REST endpoints for non-invasive optical fNIRS / HD-DOT profiles, MBLL, and BIDS-NIRS export.

Notes
-----
- ``GET /api/v1/optical/profiles`` returns the static reference catalogue of
  non-invasive CW/TD-fNIRS and HD-DOT LSL profiles (honestly marked
  ``ADAPTER_IMPLEMENTED_UNQUALIFIED``; no user biometric data).
- ``POST /api/v1/optical/mbll`` requires bearer authentication and an active
  ``PUR-BIOMETRIC`` privacy choice before running Modified Beer–Lambert Law
  haemodynamic conversion and optional short-separation scalp regression.
- ``POST /api/v1/optical/bids-nirs-export`` requires bearer authentication, an
  active ``PUR-BIOMETRIC`` privacy choice, settles one durable export unit on
  delivery, stages into an ephemeral directory, validates SNIRF + BIDS-NIRS +
  personal-data rules fail closed, streams a deterministic ZIP archive, and
  retains zero server residue. Returns HTTP 503 (releasing the export unit)
  when optional dependency ``h5py`` is not installed.
"""

from __future__ import annotations

import io
import re
import tempfile
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.research.bids_model import ExportPrivacyClassification

if TYPE_CHECKING:
    from fluctara.research.bids_nirs import BidsNirsRecording

router = APIRouter(prefix="/api/v1/optical", tags=["optical"])

_ARCHIVE_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ZIP_FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


class OpticalRouteRefusal(ValueError):
    """Caller-safe refusal raised when an optical MBLL or BIDS-NIRS request is invalid."""


class MbllRequest(BaseModel):
    """Request payload for ``POST /api/v1/optical/mbll``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    wavelengths_nm: list[float]
    intensities: list[list[float]]
    separation_mm: float = 30.0
    baseline_intensities: list[float] | None = None
    dpf_per_wavelength: list[float] | None = None
    age_years: float = 30.0
    short_hbo2_channels: list[list[float]] = Field(default_factory=list)
    short_hbr_channels: list[list[float]] = Field(default_factory=list)
    short_separations_mm: list[float] | None = None


class SnirfChannelPayload(BaseModel):
    """1-based SNIRF measurementList channel descriptor."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    source_index: int
    detector_index: int
    wavelength_index: int
    data_type: int = 1
    data_type_index: int = 1


class SnirfStimulusPayload(BaseModel):
    """SNIRF stimulus event block payload."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    data: list[tuple[float, float, float]]


class BidsNirsEventPayload(BaseModel):
    """BIDS-NIRS experimental event row."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    onset_s: float
    duration_s: float
    trial_type: str
    value: str = "n/a"


class BidsNirsRecordingPayload(BaseModel):
    """Structured optical fNIRS recording for BIDS-NIRS v1.9.0 ZIP export."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    wavelengths_nm: list[float]
    source_pos_3d: list[tuple[float, float, float]]
    detector_pos_3d: list[tuple[float, float, float]]
    source_labels: list[str]
    detector_labels: list[str]
    time_s: list[float]
    data_time_series: list[list[float]]
    measurement_list: list[SnirfChannelPayload]
    stimuli: list[SnirfStimulusPayload] = Field(default_factory=list)
    metadata_tags: dict[str, str] = Field(default_factory=dict)
    manufacturer: str = "Fluctara"
    cap_manufacturer: str = "Fluctara"
    session_label: str | None = None
    acquisition_label: str | None = None
    run_label: str | None = None
    events: list[BidsNirsEventPayload] = Field(default_factory=list)
    coordinate_system: str = "Other"
    coordinate_units: str = "mm"
    coordinate_system_description: str | None = None
    extra_sidecar_metadata: dict[str, Any] = Field(default_factory=dict)


class BidsNirsExportRequest(BaseModel):
    """Request payload for ``POST /api/v1/optical/bids-nirs-export``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    study_name: str
    classification: ExportPrivacyClassification = (
        ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
    )
    license_id: str = "AGPL-3.0-or-later"
    authors: list[str] = Field(
        default_factory=lambda: ["Fluctara Research Export", "Fluctara Study Investigators"]
    )
    pseudonymise_subjects: bool = True
    consented_participant_ids: list[str] = Field(default_factory=list)
    participant_ages: dict[str, str] | None = None
    recordings: list[BidsNirsRecordingPayload] = Field(default_factory=list)


def _archive_filename(study_name: str) -> str:
    """Create a header-safe ASCII ZIP filename from ``study_name``."""
    slug = _ARCHIVE_SLUG_RE.sub("-", study_name.lower()).strip("-")
    return f"{slug or 'fluctara-bids-nirs'}-bids-nirs.zip"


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


def _build_nirs_recordings(req: BidsNirsExportRequest) -> tuple[BidsNirsRecording, ...]:
    """Convert request payloads into validated :class:`BidsNirsRecording` records."""
    from fluctara.devices.optical.snirf_reader import (
        SnirfMeasurementChannel,
        SnirfRecording,
        SnirfStimulus,
    )
    from fluctara.research.bids_model import BidsEventRecord
    from fluctara.research.bids_nirs import BidsNirsRecording

    records: list[BidsNirsRecording] = []
    try:
        for item in req.recordings:
            snirf = SnirfRecording(
                metadata_tags=dict(item.metadata_tags),
                wavelengths_nm=tuple(item.wavelengths_nm),
                source_pos_3d=tuple(item.source_pos_3d),
                detector_pos_3d=tuple(item.detector_pos_3d),
                source_labels=tuple(item.source_labels),
                detector_labels=tuple(item.detector_labels),
                time_s=tuple(item.time_s),
                data_time_series=tuple(tuple(row) for row in item.data_time_series),
                measurement_list=tuple(
                    SnirfMeasurementChannel(
                        source_index=ch.source_index,
                        detector_index=ch.detector_index,
                        wavelength_index=ch.wavelength_index,
                        data_type=ch.data_type,
                        data_type_index=ch.data_type_index,
                    )
                    for ch in item.measurement_list
                ),
                stimuli=tuple(SnirfStimulus(name=s.name, data=tuple(s.data)) for s in item.stimuli),
            )
            records.append(
                BidsNirsRecording(
                    participant_id=item.participant_id,
                    task_name=item.task_name,
                    sampling_frequency_hz=item.sampling_frequency_hz,
                    snirf=snirf,
                    manufacturer=item.manufacturer,
                    cap_manufacturer=item.cap_manufacturer,
                    session_label=item.session_label,
                    acquisition_label=item.acquisition_label,
                    run_label=item.run_label,
                    events=tuple(
                        BidsEventRecord(
                            onset_s=ev.onset_s,
                            duration_s=ev.duration_s,
                            trial_type=ev.trial_type,
                            value=ev.value,
                        )
                        for ev in item.events
                    ),
                    coordinate_system=item.coordinate_system,
                    coordinate_units=item.coordinate_units,
                    coordinate_system_description=item.coordinate_system_description,
                    extra_sidecar_metadata=dict(item.extra_sidecar_metadata),
                )
            )
    except ValueError as exc:
        raise OpticalRouteRefusal("Invalid optical fNIRS recording specification.") from exc
    return tuple(records)


@router.get("/profiles")
def get_optical_profiles() -> dict[str, Any]:
    """Return the static reference catalogue of non-invasive optical fNIRS / HD-DOT profiles."""
    from fluctara.devices.optical.fnirs_lsl import list_optical_device_profiles

    return {
        "authority": "catalogue_only",
        "profiles": [asdict(profile) for profile in list_optical_device_profiles()],
    }


@router.post("/mbll")
def compute_optical_mbll(
    req: MbllRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute Modified Beer–Lambert Law haemoglobin series with optional scalp regression."""
    require_biometric_choice(user_id)
    from fluctara.devices.optical.mbll import compute_mbll, regress_short_separation

    try:
        result = compute_mbll(
            wavelengths_nm=req.wavelengths_nm,
            intensities=req.intensities,
            separation_mm=req.separation_mm,
            baseline_intensities=req.baseline_intensities,
            dpf_per_wavelength=req.dpf_per_wavelength,
            age_years=req.age_years,
        )
        hbo2 = result.hbo2_umol_l
        hbr = result.hbr_umol_l
        regressed = False
        if req.short_hbo2_channels:
            hbo2 = regress_short_separation(
                hbo2,
                req.short_hbo2_channels,
                short_separations_mm=req.short_separations_mm,
            )
            regressed = True
        if req.short_hbr_channels:
            hbr = regress_short_separation(
                hbr,
                req.short_hbr_channels,
                short_separations_mm=req.short_separations_mm,
            )
            regressed = True
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid optical MBLL or short-separation parameters.",
        ) from exc

    hbt = tuple(o + r for o, r in zip(hbo2, hbr, strict=True))
    return {
        "wavelengths_nm": list(result.wavelengths_nm),
        "dpf_per_wavelength": list(result.dpf_per_wavelength),
        "separation_mm": result.separation_mm,
        "short_separation_regressed": regressed,
        "hbo2_umol_l": list(hbo2),
        "hbr_umol_l": list(hbr),
        "hbt_umol_l": list(hbt),
    }


@router.post("/bids-nirs-export")
@charges_export_unit("/api/v1/optical/bids-nirs-export")
def export_bids_nirs_archive(
    req: BidsNirsExportRequest,
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Export consented optical fNIRS recordings as a validated BIDS-NIRS v1.9.0 ZIP archive."""
    require_biometric_choice(user_id)
    from fluctara.devices.optical.snirf_reader import SnirfHdf5UnavailableError
    from fluctara.research.bids_model import (
        BidsExportPolicy,
        BidsValidationError,
        ResearchConsentError,
    )
    from fluctara.research.bids_nirs import export_bids_nirs_dataset

    try:
        try:
            policy = BidsExportPolicy(
                study_name=req.study_name,
                classification=req.classification,
                license_id=req.license_id,
                authors=tuple(req.authors),
            )
        except ValueError as exc:
            raise OpticalRouteRefusal("Invalid BIDS-NIRS policy parameters.") from exc
        recordings = _build_nirs_recordings(req)
    except OpticalRouteRefusal as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    consented = set(req.consented_participant_ids)
    with tempfile.TemporaryDirectory(prefix="fluctara-bids-nirs-route-") as tmp_root:
        output_dir = Path(tmp_root) / "dataset"
        try:
            manifest = export_bids_nirs_dataset(
                recordings,
                output_dir,
                policy=policy,
                consent_checker=lambda pid: pid in consented,
                pseudonymise_subjects=req.pseudonymise_subjects,
                participant_ages=req.participant_ages,
            )
        except SnirfHdf5UnavailableError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "SNIRF v1.1 HDF5 export requires optional dependency 'h5py', "
                    "which is not installed on this server."
                ),
            ) from exc
        except ResearchConsentError as exc:
            raise HTTPException(
                status_code=400,
                detail="No submitted optical recordings hold active research export consent.",
            ) from exc
        except BidsValidationError as exc:
            raise HTTPException(
                status_code=400,
                detail="Staged BIDS-NIRS dataset failed schema or personal-data validation.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="BIDS-NIRS export parameters are inconsistent or invalid.",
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
