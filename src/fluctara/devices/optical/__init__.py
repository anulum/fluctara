# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optical fNIRS and HD-DOT Sensorics
"""Non-invasive optical CW/TD-fNIRS and HD-DOT processing, SNIRF v1.1, and LSL intake."""

from __future__ import annotations

from fluctara.devices.optical.fnirs_lsl import (
    OPTICAL_DEVICE_PROFILES,
    OpticalDeviceProfile,
    OpticalLslSample,
    capture_optical_lsl_chunk,
    convert_lsl_samples_to_mbll,
    get_optical_device_profile,
    list_optical_device_profiles,
)
from fluctara.devices.optical.mbll import (
    EXTINCTION_COEFFICIENTS_CM_INV_M_INV,
    MAX_WAVELENGTH_NM,
    MIN_WAVELENGTH_NM,
    PRAHL_1999_650_950_SHA256,
    PRAHL_1999_RETRIEVED_DATE,
    PRAHL_1999_SOURCE_URL,
    SHORT_SEPARATION_MAX_MM,
    MbllResult,
    compute_mbll,
    differential_pathlength_factor,
    extinction_coefficients,
    regress_short_separation,
)
from fluctara.devices.optical.snirf_reader import (
    REQUIRED_SNIRF_METADATA_TAGS,
    SNIRF_FORMAT_VERSION,
    VALID_SNIRF_FREQUENCY_UNITS,
    VALID_SNIRF_LENGTH_UNITS,
    VALID_SNIRF_TIME_UNITS,
    SnirfHdf5UnavailableError,
    SnirfMeasurementChannel,
    SnirfRecording,
    SnirfStimulus,
    extract_snirf_metadata_strings,
    read_snirf,
    write_snirf,
)

__all__ = [
    "EXTINCTION_COEFFICIENTS_CM_INV_M_INV",
    "MAX_WAVELENGTH_NM",
    "MIN_WAVELENGTH_NM",
    "OPTICAL_DEVICE_PROFILES",
    "PRAHL_1999_650_950_SHA256",
    "PRAHL_1999_RETRIEVED_DATE",
    "PRAHL_1999_SOURCE_URL",
    "REQUIRED_SNIRF_METADATA_TAGS",
    "SHORT_SEPARATION_MAX_MM",
    "SNIRF_FORMAT_VERSION",
    "VALID_SNIRF_FREQUENCY_UNITS",
    "VALID_SNIRF_LENGTH_UNITS",
    "VALID_SNIRF_TIME_UNITS",
    "MbllResult",
    "OpticalDeviceProfile",
    "OpticalLslSample",
    "SnirfHdf5UnavailableError",
    "SnirfMeasurementChannel",
    "SnirfRecording",
    "SnirfStimulus",
    "capture_optical_lsl_chunk",
    "compute_mbll",
    "convert_lsl_samples_to_mbll",
    "differential_pathlength_factor",
    "extinction_coefficients",
    "extract_snirf_metadata_strings",
    "get_optical_device_profile",
    "list_optical_device_profiles",
    "read_snirf",
    "regress_short_separation",
    "write_snirf",
]
