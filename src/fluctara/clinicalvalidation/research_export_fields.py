# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research export field meanings
"""Distinguish sample times from readings even when both are numeric."""

from __future__ import annotations

from math import isfinite

TIME_FIELDS = ("timestamp", "start_time", "end_time", "created_at", "recorded_at", "date")
"""Time fields in the order used for date filtering."""

RATE_KEYS = ("sampling_frequency_hz", "sampling_rate_hz", "sampling_frequency", "sampling_rate")
"""EEG fields that declare a sampling rate in hertz."""

# Only these fields may carry a number through full de-identification unchanged.
# The dictionary type alone is ambiguous. EEG timestamp is a float, and the
# questionnaire response may be either a numeric score or a date.
_MEASUREMENTS = {
    "sessions": frozenset({"duration_seconds", "beat_frequency", "carrier_frequency"}),
    "questionnaires": frozenset({"response_value"}),
    "eeg": frozenset(
        {
            "voltage",
            "quality",
            "delta_power",
            "theta_power",
            "alpha_power",
            "beta_power",
            "gamma_power",
            *RATE_KEYS,
        }
    ),
    "biometrics": frozenset({"heart_rate", "hrv_rmssd", "hrv_sdnn", "stress_index", "coherence"}),
    "effectiveness": frozenset(
        {
            "overall_score",
            "biometric_score",
            "subjective_score",
            "entrainment_score",
            "engagement_score",
        }
    ),
    "audio_params": frozenset(
        {"carrier_frequency", "beat_frequency", "modulation_depth", "volume"}
    ),
}

ALL_MEASUREMENTS = frozenset[str]().union(*_MEASUREMENTS.values())
"""Known readings for a standalone record with no table context."""


def measurement_fields(table: str) -> frozenset[str]:
    """Return just the measurement names declared for this table."""
    return _MEASUREMENTS.get(table, frozenset())


def keep_scalar(name: str, value: object, measurements: frozenset[str]) -> bool:
    """Recognise flags and declared readings before interpreting possible dates."""
    if name in TIME_FIELDS:
        return False
    if isinstance(value, bool):
        return not name.endswith("_id")
    if name not in measurements:
        return False
    return isinstance(value, int) or (isinstance(value, float) and isfinite(value))
