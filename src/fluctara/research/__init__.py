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
    identified_bids_subject_id,
    pseudonymise_bids_subject_id,
)
from fluctara.research.bids_model import (
    BIDS_SPEC_VERSION,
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
from fluctara.research.bids_telemetry import read_telemetry_parquet
from fluctara.research.bids_validation import (
    run_official_bids_validator,
    validate_bids_eeg_dataset,
)
from fluctara.research.brainvision import read_brainvision_eeg, write_brainvision_eeg

__all__ = [
    "BIDS_SPEC_VERSION",
    "BidsChannelSpec",
    "BidsEegRecording",
    "BidsEventRecord",
    "BidsExportManifest",
    "BidsExportPolicy",
    "BidsValidationError",
    "BidsValidationReport",
    "ExportPrivacyClassification",
    "ResearchConsentError",
    "export_bids_eeg_dataset",
    "identified_bids_subject_id",
    "pseudonymise_bids_subject_id",
    "read_brainvision_eeg",
    "read_telemetry_parquet",
    "run_official_bids_validator",
    "validate_bids_eeg_dataset",
    "write_brainvision_eeg",
]
