# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS-EEG v1.9.0 data model
"""The records, policy, reports and errors of a BIDS-EEG v1.9.0 export.

A participant's recording is described by :class:`BidsEegRecording` with its
:class:`BidsChannelSpec` channels and :class:`BidsEventRecord` events. An export runs
under a :class:`BidsExportPolicy`, is checked into a :class:`BidsValidationReport`, and
returns a :class:`BidsExportManifest`.

Note
----
Pseudonymised EEG recordings remain **personal data** under GDPR and Swiss nDSG. An
export that keeps raw participant identifiers is classified as
:attr:`ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED`.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fluctara.research.bids_hed import validate_hed_string

BIDS_SPEC_VERSION = "1.9.0"
"""Validated Brain Imaging Data Structure specification version for pure-EEG exports."""

BIDS_MULTIMODAL_SPEC_VERSION = "1.11.1"
"""Validated BIDS specification version for multimodal physio and eye-tracking exports.

BIDS Extension Proposal 020 (Eye Tracking, ``PhysioType: "eyetrack"``) was merged
into BIDS v1.11.0; Fluctara validates multimodal exports against BIDS v1.11.1
(``bids-standard/bids-specification`` tag ``v1.11.1``, commit ``f7a04bc2``).
"""

SUPPORTED_BIDS_SPEC_VERSIONS: tuple[str, ...] = ("1.9.0", "1.11.0", "1.11.1")
"""Accepted ``BIDSVersion`` strings in ``dataset_description.json``."""

LABEL_PATTERN = re.compile(r"^[a-zA-Z0-9]+$")
"""A BIDS entity label: ASCII letters and digits only."""

SUBJECT_PATTERN = re.compile(r"^sub-[a-zA-Z0-9]+$")
"""A BIDS subject identifier: ``sub-`` followed by a label."""


class ExportPrivacyClassification(StrEnum):
    """Legal privacy classification of a generated research export."""

    PERSONAL_DATA_PSEUDONYMISED = "personal_data_pseudonymised"
    PERSONAL_DATA_IDENTIFIED = "personal_data_identified"
    ANONYMISED_AGGREGATE = "anonymised_aggregate"


class ResearchConsentError(ValueError):
    """Raised when no supplied recordings hold active research export consent."""


class BidsValidationError(ValueError):
    """Raised fail-closed when a staged BIDS dataset fails validation prior to publication."""

    def __init__(self, message: str, *, report: BidsValidationReport | None = None) -> None:
        """Keep the message and the validation report that caused it.

        Parameters
        ----------
        message : str
            Human-readable summary of every error and PII finding.
        report : BidsValidationReport | None
            The report that failed, when one was produced.
        """
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class BidsChannelSpec:
    """Descriptor for one EEG or auxiliary channel in ``*_channels.tsv``.

    Attributes
    ----------
    name : str
        Channel label (for example ``Fp1`` or ``Cz``).
    channel_type : str
        BIDS channel type code (default ``"EEG"``).
    units : str
        Physical measurement unit (default ``"uV"``).
    sampling_frequency_hz : float
        Channel sampling rate in hertz.
    status : str
        BIDS channel status (``"good"`` or ``"bad"``).
    """

    name: str
    channel_type: str = "EEG"
    units: str = "uV"
    sampling_frequency_hz: float = 250.0
    status: str = "good"

    def __post_init__(self) -> None:
        """Refuse an empty name, a non-positive rate or an unknown status.

        Raises
        ------
        ValueError
            When a field is outside its allowed values.
        """
        if not self.name.strip():
            raise ValueError("Channel name must be non-empty.")
        if not math.isfinite(self.sampling_frequency_hz) or self.sampling_frequency_hz <= 0:
            raise ValueError("Channel sampling_frequency_hz must be positive and finite.")
        if self.status not in {"good", "bad"}:
            raise ValueError("Channel status must be 'good' or 'bad'.")


@dataclass(frozen=True)
class BidsEventRecord:
    """One timed experimental event row in ``*_events.tsv``.

    Attributes
    ----------
    onset_s : float
        Non-negative event onset relative to recording start in seconds.
    duration_s : float
        Non-negative event duration in seconds.
    trial_type : str
        Event class label (for example ``stimulus_onset`` or ``phase_lock``).
    value : str
        Optional event value string (BIDS missing value ``"n/a"`` by default).
    hed : str | None
        Optional Hierarchical Event Descriptors (HED v8.3.0) tag string.
    """

    onset_s: float
    duration_s: float
    trial_type: str
    value: str = "n/a"
    hed: str | None = None

    def __post_init__(self) -> None:
        """Refuse negative or non-finite timing, empty trial type, or invalid HED.

        Raises
        ------
        ValueError
            When a field is outside its allowed values.
        """
        if not math.isfinite(self.onset_s) or self.onset_s < 0:
            raise ValueError("Event onset_s must be non-negative and finite.")
        if not math.isfinite(self.duration_s) or self.duration_s < 0:
            raise ValueError("Event duration_s must be non-negative and finite.")
        if not self.trial_type.strip():
            raise ValueError("Event trial_type must be non-empty.")
        if self.hed is not None:
            validate_hed_string(self.hed, allow_placeholder=False)


@dataclass(frozen=True)
class BidsEegRecording:
    """One participant's continuous EEG recording ready for BIDS v1.9.0 export.

    Attributes
    ----------
    participant_id : str
        Internal account or participant identifier (pseudonymised before write).
    task_name : str
        Alphanumeric BIDS task label (for example ``entrainment``).
    sampling_frequency_hz : float
        Nominal EEG sampling rate in hertz.
    channels : tuple[BidsChannelSpec, ...]
        Ordered channel specifications matching columns of ``samples_uv``.
    samples_uv : tuple[tuple[float, ...], ...]
        Sample-major matrix ``[sample_index][channel_index]`` of finite microvolt values.
    events : tuple[BidsEventRecord, ...]
        Optional experimental event annotations.
    power_line_frequency_hz : float
        Mains line frequency (50.0 or 60.0 Hz per BIDS-EEG).
    eeg_reference : str
        Reference electrode placement description (for example ``CMS/DRL``).
    manufacturer : str
        Acquisition device manufacturer string.
    software_filters : str | dict[str, Any]
        Required BIDS-EEG v1.9.0 ``SoftwareFilters`` value (``"n/a"`` or filter object).
    session_label : str | None
        Optional alphanumeric BIDS session label (without ``ses-`` prefix).
    run_label : str | None
        Optional alphanumeric BIDS run label (without ``run-`` prefix).
    extra_sidecar_metadata : dict[str, Any]
        Optional extra JSON sidecar keys merged into ``*_eeg.json`` (scanned for PII).
    trial_type_hed : dict[str, str]
        Optional HED v8.3.0 definitions by ``trial_type`` written to ``*_events.json``.
    """

    participant_id: str
    task_name: str
    sampling_frequency_hz: float
    channels: tuple[BidsChannelSpec, ...]
    samples_uv: tuple[tuple[float, ...], ...]
    events: tuple[BidsEventRecord, ...] = ()
    power_line_frequency_hz: float = 50.0
    eeg_reference: str = "CMS/DRL"
    manufacturer: str = "Fluctara"
    software_filters: str | dict[str, Any] = "n/a"
    session_label: str | None = None
    run_label: str | None = None
    extra_sidecar_metadata: dict[str, Any] = field(default_factory=dict)
    trial_type_hed: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Refuse labels, rates, filters or samples that BIDS-EEG v1.9.0 cannot carry.

        Raises
        ------
        ValueError
            When a label is not alphanumeric, a rate is not positive, the filter value is
            neither ``"n/a"`` nor a non-empty object, or the sample matrix is empty,
            ragged or not finite.
        """
        if not self.participant_id.strip():
            raise ValueError("participant_id must be non-empty.")
        if not LABEL_PATTERN.match(self.task_name):
            raise ValueError("BIDS task_name must be strictly alphanumeric.")
        if self.session_label is not None and not LABEL_PATTERN.match(self.session_label):
            raise ValueError("BIDS session_label must be strictly alphanumeric.")
        if self.run_label is not None and not LABEL_PATTERN.match(self.run_label):
            raise ValueError("BIDS run_label must be strictly alphanumeric.")
        if not math.isfinite(self.sampling_frequency_hz) or self.sampling_frequency_hz <= 0:
            raise ValueError("sampling_frequency_hz must be positive and finite.")
        if self.power_line_frequency_hz not in {50.0, 60.0}:
            raise ValueError("power_line_frequency_hz must be 50.0 or 60.0 Hz.")
        if self.software_filters != "n/a" and not (
            isinstance(self.software_filters, dict) and len(self.software_filters) > 0
        ):
            raise ValueError("software_filters must be 'n/a' or a non-empty dictionary.")
        if not self.channels:
            raise ValueError("At least one channel specification is required.")
        if not self.samples_uv:
            raise ValueError("At least one sample row is required.")
        expected_width = len(self.channels)
        for row in self.samples_uv:
            if len(row) != expected_width:
                raise ValueError("Every sample row must match the number of channels.")
            for val in row:
                if not math.isfinite(val):
                    raise ValueError("All EEG samples must be finite numbers.")
        for key, hed_value in self.trial_type_hed.items():
            if not key.strip():
                raise ValueError("trial_type_hed keys must be non-empty.")
            validate_hed_string(hed_value, allow_placeholder=False)


@dataclass(frozen=True)
class BidsExportPolicy:
    """Governance policy applied to a BIDS-EEG v1.9.0 dataset export.

    Attributes
    ----------
    study_name : str
        Human-readable dataset name written into ``dataset_description.json``.
    classification : ExportPrivacyClassification
        Explicit GDPR/nDSG privacy classification of the dataset.
    license_id : str
        SPDX licence identifier recorded in ``dataset_description.json``.
    authors : tuple[str, ...]
        Author entries written into ``dataset_description.json``.
    hed_version : str | None
        Optional explicit HED schema version for ``dataset_description.json``;
        when ``None``, :data:`fluctara.research.bids_hed.DEFAULT_HED_VERSION` is
        added automatically whenever HED annotations are exported.
    bids_version : str | None
        Optional explicit ``BIDSVersion`` for ``dataset_description.json`` from
        :data:`SUPPORTED_BIDS_SPEC_VERSIONS`. When ``None``, pure-EEG exports
        default to :data:`BIDS_SPEC_VERSION` (``"1.9.0"``) and multimodal exports
        default to :data:`BIDS_MULTIMODAL_SPEC_VERSION` (``"1.11.1"``).
    """

    study_name: str
    classification: ExportPrivacyClassification = (
        ExportPrivacyClassification.PERSONAL_DATA_PSEUDONYMISED
    )
    license_id: str = "AGPL-3.0-or-later"
    authors: tuple[str, ...] = ("Fluctara Research Export", "Fluctara Study Investigators")
    hed_version: str | None = None
    bids_version: str | None = None

    def __post_init__(self) -> None:
        """Refuse an empty study name, blank HED version, or unsupported BIDS version.

        Raises
        ------
        ValueError
            When ``study_name`` is blank, ``hed_version`` is blank, or
            ``bids_version`` is outside :data:`SUPPORTED_BIDS_SPEC_VERSIONS`.
        """
        if not self.study_name.strip():
            raise ValueError("study_name must be non-empty.")
        if self.hed_version is not None and not self.hed_version.strip():
            raise ValueError("hed_version must be non-empty when specified.")
        if self.bids_version is not None and self.bids_version not in SUPPORTED_BIDS_SPEC_VERSIONS:
            raise ValueError(
                f"bids_version must be one of {SUPPORTED_BIDS_SPEC_VERSIONS}, "
                f"got {self.bids_version!r}."
            )


@dataclass(frozen=True)
class BidsValidationReport:
    """Validation result of a BIDS-EEG dataset: errors, personal-data findings, validator status.

    Attributes
    ----------
    valid : bool
        True when zero BIDS v1.9.0 schema errors and zero PII findings occurred.
    bids_version : str
        Validated BIDS specification version string.
    checked_files : tuple[str, ...]
        Relative paths inspected during validation.
    errors : tuple[str, ...]
        Structural or metadata BIDS v1.9.0 violations.
    pii_findings : tuple[str, ...]
        Raw PII or forbidden identifier matches detected in exported files.
    official_validator_ran : bool
        True when the external official ``bids-validator`` CLI ran on the tree.
    official_validator_version : str | None
        Version string reported by the external ``bids-validator`` CLI if invoked.
    """

    valid: bool
    bids_version: str
    checked_files: tuple[str, ...]
    errors: tuple[str, ...]
    pii_findings: tuple[str, ...]
    official_validator_ran: bool = False
    official_validator_version: str | None = None


@dataclass(frozen=True)
class BidsExportManifest:
    """Summary manifest returned after exporting and validating a BIDS v1.9.0 dataset.

    Attributes
    ----------
    bids_version : str
        BIDS version string written to ``dataset_description.json``.
    classification : ExportPrivacyClassification
        Explicit GDPR/nDSG privacy classification of this export.
    exported_subjects : tuple[str, ...]
        BIDS subject identifiers (``sub-<label>``) included.
    excluded_without_consent : int
        Count of input recordings excluded because research export consent was absent/withdrawn.
    files : tuple[str, ...]
        Relative file paths created inside the export root directory.
    telemetry_format : str
        Companion telemetry format emitted (``"hdf5"``, ``"parquet"``, or ``"jsonl"``).
    telemetry_path : str
        Relative path of the companion telemetry file inside the export root.
    validation : BidsValidationReport
        Pre-publication BIDS v1.9.0 and PII-redaction validation report.
    """

    bids_version: str
    classification: ExportPrivacyClassification
    exported_subjects: tuple[str, ...]
    excluded_without_consent: int
    files: tuple[str, ...]
    telemetry_format: str
    telemetry_path: str
    validation: BidsValidationReport
