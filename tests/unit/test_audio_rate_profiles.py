# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Tests for explicit native audio-rate profiles."""

import pytest

from fluctara.audio.rate_profiles import (
    SUPPORTED_AUDIO_RATE_PROFILES,
    AudioRateProfile,
    audio_rate_profile,
)


def test_rate_profiles_cover_the_declared_native_families() -> None:
    assert [profile.sample_rate_hz for profile in SUPPORTED_AUDIO_RATE_PROFILES] == [
        44_100,
        48_000,
        88_200,
        96_000,
        192_000,
    ]
    assert audio_rate_profile(48_000).official_ebu_vector_scope.startswith("EBU Loudness")
    assert audio_rate_profile(44_100).rate_family == audio_rate_profile(88_200).rate_family
    assert audio_rate_profile(96_000).interpolated_rate_hz == 192_000


def test_rate_profile_rejects_undeclared_or_inconsistent_rates() -> None:
    with pytest.raises(ValueError, match="expected one of"):
        audio_rate_profile(32_000)
    with pytest.raises(ValueError, match="positive"):
        AudioRateProfile("invalid", 0, "invalid", 1, 0, "none")
    with pytest.raises(ValueError, match="must equal"):
        AudioRateProfile("invalid", 48_000, "invalid", 4, 96_000, "none")
