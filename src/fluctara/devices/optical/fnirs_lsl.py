# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optical fNIRS and HD-DOT LSL Profiles and Intake
"""Non-invasive optical CW/TD-fNIRS and HD-DOT LSL profiles and real ``pylsl`` intake.

Every profile is declared ``ADAPTER_IMPLEMENTED_UNQUALIFIED`` until verified on
real bench hardware, and local LSL inlet connections are strictly refused on
hosted production servers via :func:`fluctara.config.local_hardware_transports_enabled`.

References
----------
- Artinis Medical Systems (Brite / Portalite / OctaMon): OxySoft LSL ``NIRS``
  output, nominal dual-wavelength 760 / 850 nm CW-fNIRS.
- NIRx Medical Technologies (NIRSport2): Aurora LSL ``NIRS`` stream, nominal
  760 / 850 nm CW-fNIRS at 10.17 Hz.
- Cortivision (Photon Cap): LSL ``NIRS`` stream, nominal 760 / 850 nm CW-fNIRS.
- Gowerlabs (LUMO): HD-DOT LSL ``NIRS`` stream, nominal 735 / 850 nm LEDs.
- Kernel (Flow / Flow2 TD-fNIRS): nominal 690 / 850 nm picosecond laser diodes
  at 7.14 Hz whole-head frame rate (Ban et al., *Journal of Biomedical Optics*
  27(7):074710, 2022).
- Optohive (Modular fNIRS): LSL ``NIRS`` stream, nominal 760 / 850 nm CW-fNIRS.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import pylsl

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.optical.mbll import MbllResult, compute_mbll


@dataclass(frozen=True)
class OpticalDeviceProfile:
    """Descriptor for one non-invasive optical CW/TD-fNIRS or HD-DOT hardware family.

    Attributes
    ----------
    profile_id : str
        Stable lowercase identifier.
    display_name : str
        Human-readable vendor and product family name.
    modality : Literal["cw_fnirs", "td_fnirs", "hd_dot"]
        Optical neuroimaging acquisition modality.
    lsl_stream_type : str
        Expected Lab Streaming Layer stream type (typically ``"NIRS"``).
    wavelengths_nm : tuple[float, ...]
        Nominal optical source wavelengths in nanometres.
    nominal_rate_hz : float
        Nominal sampling rate in hertz.
    supports_short_separation : bool
        Whether the system supports short-separation (``<= 15 mm``) scalp channels.
    qualification_status : str
        Honest bench qualification state (``"ADAPTER_IMPLEMENTED_UNQUALIFIED"``).
    transport : str
        Required acquisition transport (``"lsl_local"``).
    """

    profile_id: str
    display_name: str
    modality: Literal["cw_fnirs", "td_fnirs", "hd_dot"]
    lsl_stream_type: str
    wavelengths_nm: tuple[float, ...]
    nominal_rate_hz: float
    supports_short_separation: bool
    qualification_status: str = "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    transport: str = "lsl_local"


OPTICAL_DEVICE_PROFILES: tuple[OpticalDeviceProfile, ...] = (
    OpticalDeviceProfile(
        profile_id="artinis_brite",
        display_name="Artinis Brite / Portalite / OctaMon",
        modality="cw_fnirs",
        lsl_stream_type="NIRS",
        wavelengths_nm=(760.0, 850.0),
        nominal_rate_hz=25.0,
        supports_short_separation=True,
    ),
    OpticalDeviceProfile(
        profile_id="nirx_nirsport2",
        display_name="NIRx NIRSport2",
        modality="cw_fnirs",
        lsl_stream_type="NIRS",
        wavelengths_nm=(760.0, 850.0),
        nominal_rate_hz=10.17,
        supports_short_separation=True,
    ),
    OpticalDeviceProfile(
        profile_id="cortivision_photon",
        display_name="Cortivision Photon Cap",
        modality="cw_fnirs",
        lsl_stream_type="NIRS",
        wavelengths_nm=(760.0, 850.0),
        nominal_rate_hz=10.0,
        supports_short_separation=True,
    ),
    OpticalDeviceProfile(
        profile_id="gowerlabs_lumo",
        display_name="Gowerlabs LUMO HD-DOT",
        modality="hd_dot",
        lsl_stream_type="NIRS",
        wavelengths_nm=(735.0, 850.0),
        nominal_rate_hz=10.0,
        supports_short_separation=True,
    ),
    OpticalDeviceProfile(
        profile_id="kernel_flow2",
        display_name="Kernel Flow2 TD-fNIRS",
        modality="td_fnirs",
        lsl_stream_type="NIRS",
        wavelengths_nm=(690.0, 850.0),
        nominal_rate_hz=7.14,
        supports_short_separation=True,
    ),
    OpticalDeviceProfile(
        profile_id="optohive_fnirs",
        display_name="Optohive Modular fNIRS",
        modality="cw_fnirs",
        lsl_stream_type="NIRS",
        wavelengths_nm=(760.0, 850.0),
        nominal_rate_hz=10.0,
        supports_short_separation=True,
    ),
)
"""Validated non-invasive optical fNIRS and HD-DOT LSL profiles."""

_PROFILES_BY_ID = {profile.profile_id: profile for profile in OPTICAL_DEVICE_PROFILES}


@dataclass(frozen=True)
class OpticalLslSample:
    """One clock-corrected optical sample received from an LSL inlet.

    Attributes
    ----------
    timestamp_s : float
        Raw LSL sender timestamp in seconds.
    corrected_timestamp_s : float
        Timestamp after applying ``StreamInlet.time_correction()``.
    clock_offset_s : float
        Clock offset in seconds measured on the LSL inlet.
    channels : tuple[float, ...]
        Finite channel values for the optical frame.
    """

    timestamp_s: float
    corrected_timestamp_s: float
    clock_offset_s: float
    channels: tuple[float, ...]


def list_optical_device_profiles() -> tuple[OpticalDeviceProfile, ...]:
    """Return every registered non-invasive optical fNIRS / HD-DOT profile."""
    return OPTICAL_DEVICE_PROFILES


def get_optical_device_profile(profile_id: str) -> OpticalDeviceProfile:
    """Resolve one optical profile by ``profile_id``.

    Parameters
    ----------
    profile_id : str
        Registered optical profile identifier.

    Returns
    -------
    OpticalDeviceProfile
        Matching profile descriptor.

    Raises
    ------
    KeyError
        When ``profile_id`` is not registered.
    """
    if profile_id not in _PROFILES_BY_ID:
        raise KeyError(f"Unknown optical device profile: {profile_id!r}")
    return _PROFILES_BY_ID[profile_id]


def capture_optical_lsl_chunk(
    *,
    stream_name: str | None = None,
    stream_type: str = "NIRS",
    min_samples: int = 1,
    resolve_timeout_s: float = 0.5,
    pull_timeout_s: float = 0.25,
    max_wait_s: float = 2.0,
) -> tuple[OpticalLslSample, ...]:
    """Capture a bounded chunk of optical samples from a local LSL stream.

    Parameters
    ----------
    stream_name : str | None
        Optional exact LSL stream name filter.
    stream_type : str
        LSL stream type property to resolve (default ``"NIRS"``).
    min_samples : int
        Minimum number of samples to collect before returning (``>= 1``).
    resolve_timeout_s : float
        Stream discovery and clock-correction timeout in seconds.
    pull_timeout_s : float
        Per-call ``pull_chunk`` wait timeout in seconds.
    max_wait_s : float
        Total collection deadline in seconds.

    Returns
    -------
    tuple[OpticalLslSample, ...]
        Collected clock-corrected optical samples.

    Raises
    ------
    LocalHardwareRuntimeRequiredError
        When invoked under the hosted production profile.
    ValueError
        When parameters are invalid, no matching stream is discovered, a sample
        contains a non-finite value, or fewer than ``min_samples`` arrive.
    """
    if not local_hardware_transports_enabled():
        raise LocalHardwareRuntimeRequiredError()
    if min_samples < 1:
        raise ValueError("min_samples must be >= 1.")
    if resolve_timeout_s <= 0.0 or pull_timeout_s <= 0.0 or max_wait_s <= 0.0:
        raise ValueError("LSL timeouts must be positive.")

    streams = pylsl.resolve_byprop("type", stream_type, 1, resolve_timeout_s)
    if stream_name is not None:
        streams = [info for info in streams if info.name() == stream_name]
    if not streams:
        raise ValueError(f"No LSL stream found for type={stream_type!r}, name={stream_name!r}.")

    inlet = pylsl.StreamInlet(streams[0])
    collected: list[OpticalLslSample] = []
    try:
        handshake_timeout = max(2.0, resolve_timeout_s)
        inlet.open_stream(timeout=handshake_timeout)
        offset_s = float(inlet.time_correction(timeout=handshake_timeout))
        deadline = time.monotonic() + max_wait_s
        while len(collected) < min_samples and time.monotonic() < deadline:
            remaining = max(0.01, min(pull_timeout_s, deadline - time.monotonic()))
            chunk, timestamps = inlet.pull_chunk(timeout=remaining)
            # Without a destination buffer pylsl returns two lists; its annotation also allows None.
            assert chunk is not None and timestamps is not None
            for row, ts in zip(chunk, timestamps, strict=True):
                vals = tuple(float(v) for v in row)
                raw_ts = float(ts)
                if not math.isfinite(raw_ts) or any(not math.isfinite(v) for v in vals):
                    raise ValueError("Received non-finite optical value or timestamp from LSL.")
                collected.append(
                    OpticalLslSample(
                        timestamp_s=raw_ts,
                        corrected_timestamp_s=raw_ts + offset_s,
                        clock_offset_s=offset_s,
                        channels=vals,
                    )
                )
    finally:
        inlet.close_stream()

    if len(collected) < min_samples:
        raise ValueError(
            f"Optical LSL stream yielded {len(collected)} sample(s), "
            f"expected at least {min_samples}."
        )
    return tuple(collected)


def convert_lsl_samples_to_mbll(
    samples: Sequence[OpticalLslSample],
    *,
    wavelengths_nm: Sequence[float],
    separation_mm: float = 30.0,
    age_years: float = 30.0,
) -> MbllResult:
    """Convert captured optical LSL intensity samples to ``Δ[HbO2]``, ``Δ[HbR]``, and ``Δ[HbT]``.

    Applies continuous-wave Modified Beer–Lambert Law intensity attenuation
    (``ΔOD = −log10(I / I0)``) using Prahl (1999) extinction coefficients and
    Scholkmann & Wolf (2013) DPF. For time-domain systems (such as Kernel Flow2),
    this operates only on integrated CW intensity / total photon-count streams,
    not time-of-flight moment or histogram reconstruction.

    Parameters
    ----------
    samples : Sequence[OpticalLslSample]
        Captured LSL optical samples whose channel order matches ``wavelengths_nm``.
    wavelengths_nm : Sequence[float]
        Wavelengths in nanometres corresponding to each channel column.
    separation_mm : float
        Source–detector optode separation in millimetres.
    age_years : float
        Participant age in years for Scholkmann & Wolf (2013) DPF calculation.

    Returns
    -------
    MbllResult
        Converted haemodynamic series in ``µmol/L``.
    """
    return compute_mbll(
        wavelengths_nm=wavelengths_nm,
        intensities=[sample.channels for sample in samples],
        separation_mm=separation_mm,
        age_years=age_years,
    )
