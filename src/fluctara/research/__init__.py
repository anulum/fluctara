# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research

"""Research studies: in-memory suite, ORM store behind the routes, and data exports."""

from fluctara.research.bids_export import (
    export_bids_eeg_dataset,
    export_bids_multimodal_dataset,
    identified_bids_subject_id,
    pseudonymise_bids_subject_id,
)
from fluctara.research.bids_hed import (
    DEFAULT_HED_VERSION,
    FLUCTARA_TRIAL_TYPE_HED,
    build_events_sidecar,
    deduplicate_row_hed,
    resolve_trial_type_hed,
    validate_events_hed_files,
    validate_hed_string,
)
from fluctara.research.bids_model import (
    BIDS_MULTIMODAL_SPEC_VERSION,
    BIDS_SPEC_VERSION,
    SUPPORTED_BIDS_SPEC_VERSIONS,
    BidsChannelSpec,
    BidsEegRecording,
    BidsEventRecord,
    BidsExportManifest,
    BidsExportPolicy,
    BidsValidationError,
    BidsValidationReport,
    ExportPrivacyClassification,
    ResearchConsentError,
)
from fluctara.research.bids_multimodal import (
    BIDS_ENTITY_ORDER,
    EYETRACK_REQUIRED_INITIAL_COLUMNS,
    MAX_DECOMPRESSED_TSV_BYTES,
    BidsEyetrackColumnSpec,
    BidsEyetrackRecording,
    BidsPhysioChannelSpec,
    BidsPhysioRecording,
    BidsStimulusPresentation,
    RecordedEye,
    SampleCoordinateSystem,
    build_bids_entity_stem,
    read_bids_eyetrack,
    read_bids_physio,
    read_bounded_gzip_text,
    write_bids_eyetrack,
    write_bids_physio,
)
from fluctara.research.bids_telemetry import read_telemetry_parquet
from fluctara.research.bids_validation import (
    validate_bids_eeg_dataset,
    validate_bids_multimodal_dataset,
)
from fluctara.research.bids_validator import BidsValidatorTimeouts, run_official_bids_validator
from fluctara.research.bids_validator_report import parse_official_bids_validator_report
from fluctara.research.brainvision import read_brainvision_eeg, write_brainvision_eeg

__all__ = [
    "BIDS_ENTITY_ORDER",
    "BIDS_MULTIMODAL_SPEC_VERSION",
    "BIDS_SPEC_VERSION",
    "DEFAULT_HED_VERSION",
    "EYETRACK_REQUIRED_INITIAL_COLUMNS",
    "FLUCTARA_TRIAL_TYPE_HED",
    "MAX_DECOMPRESSED_TSV_BYTES",
    "SUPPORTED_BIDS_SPEC_VERSIONS",
    "BidsChannelSpec",
    "BidsEegRecording",
    "BidsEventRecord",
    "BidsExportManifest",
    "BidsExportPolicy",
    "BidsEyetrackColumnSpec",
    "BidsEyetrackRecording",
    "BidsPhysioChannelSpec",
    "BidsPhysioRecording",
    "BidsStimulusPresentation",
    "BidsValidationError",
    "BidsValidationReport",
    "BidsValidatorTimeouts",
    "ExportPrivacyClassification",
    "RecordedEye",
    "ResearchConsentError",
    "SampleCoordinateSystem",
    "build_bids_entity_stem",
    "build_events_sidecar",
    "deduplicate_row_hed",
    "export_bids_eeg_dataset",
    "export_bids_multimodal_dataset",
    "identified_bids_subject_id",
    "parse_official_bids_validator_report",
    "pseudonymise_bids_subject_id",
    "read_bids_eyetrack",
    "read_bids_physio",
    "read_bounded_gzip_text",
    "read_brainvision_eeg",
    "read_telemetry_parquet",
    "resolve_trial_type_hed",
    "run_official_bids_validator",
    "validate_bids_eeg_dataset",
    "validate_bids_multimodal_dataset",
    "validate_events_hed_files",
    "validate_hed_string",
    "write_bids_eyetrack",
    "write_bids_physio",
    "write_brainvision_eeg",
]
