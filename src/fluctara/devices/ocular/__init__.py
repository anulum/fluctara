# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ocular Sensorics (Pupillometry, Gazepoint TCP & Periocular EOG)
"""Hardware eye-tracking, 200 Hz infrared pupillometry, Gazepoint TCP, and periocular EOG."""

from __future__ import annotations

from fluctara.devices.ocular.eog_extractor import (
    DEFAULT_BLINK_MASK_HALF_WINDOW_S,
    DEFAULT_BLINK_THRESHOLD_UV,
    DEFAULT_SACCADE_VELOCITY_UV_S,
    EogSummary,
    extract_eog_events,
)
from fluctara.devices.ocular.gazepoint_tcp import (
    DEFAULT_GAZEPOINT_PORT,
    GAZEPOINT_ENABLE_COMMANDS,
    MAX_GAZEPOINT_LINE_BYTES,
    MAX_GAZEPOINT_READ_BYTES,
    parse_gazepoint_eye_3d_pupil_mm,
    parse_gazepoint_rec_line,
    read_local_gazepoint_tcp_samples,
    validate_local_gazepoint_host,
)
from fluctara.devices.ocular.pupil_lsl import (
    DEFAULT_MAX_BLINK_INTERP_MS,
    DEFAULT_MIN_CONFIDENCE,
    MAX_PHYSIOLOGICAL_PUPIL_MM,
    MIN_PHYSIOLOGICAL_PUPIL_MM,
    OCULAR_DEVICE_PROFILES,
    TONIC_DILATION_LOGISTIC_SLOPE_PER_MM,
    OcularDeviceProfile,
    OcularLslChannelMap,
    OcularLslSchemaError,
    PupilGazeSample,
    PupillometrySummary,
    analyse_pupillometry,
    capture_pupil_lsl_chunk,
    resolve_ocular_lsl_channel_map,
)

__all__ = [
    "DEFAULT_BLINK_MASK_HALF_WINDOW_S",
    "DEFAULT_BLINK_THRESHOLD_UV",
    "DEFAULT_GAZEPOINT_PORT",
    "DEFAULT_MAX_BLINK_INTERP_MS",
    "DEFAULT_MIN_CONFIDENCE",
    "DEFAULT_SACCADE_VELOCITY_UV_S",
    "GAZEPOINT_ENABLE_COMMANDS",
    "MAX_GAZEPOINT_LINE_BYTES",
    "MAX_GAZEPOINT_READ_BYTES",
    "MAX_PHYSIOLOGICAL_PUPIL_MM",
    "MIN_PHYSIOLOGICAL_PUPIL_MM",
    "OCULAR_DEVICE_PROFILES",
    "TONIC_DILATION_LOGISTIC_SLOPE_PER_MM",
    "EogSummary",
    "OcularDeviceProfile",
    "OcularLslChannelMap",
    "OcularLslSchemaError",
    "PupilGazeSample",
    "PupillometrySummary",
    "analyse_pupillometry",
    "capture_pupil_lsl_chunk",
    "extract_eog_events",
    "parse_gazepoint_eye_3d_pupil_mm",
    "parse_gazepoint_rec_line",
    "read_local_gazepoint_tcp_samples",
    "resolve_ocular_lsl_channel_map",
    "validate_local_gazepoint_host",
]
