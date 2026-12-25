# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Procedures
"""Versioned bench procedures for the implemented device adapter paths.

A procedure names the operator steps for one evidence tier, the checks the
evaluator measures and, for each pass/fail check, a limit taken from a cited
primary source (:mod:`fluctara.devices.bench.sources`). Acceptance policy
version 1 (FLUCTARA PM, 2026-12-04) applies: loss, gap-disclosure and jitter
limits for radio links, test-signal amplitude and vendor-unspecified rate
accuracy are measured only.

Only the OpenBCI Cyton and Cyton+Daisy BrainFlow paths have a sourced
signal-path reference in version 1: the ADS1299 internal test signal. A
path without a sourced reference stays incomplete. Cloud imports use
protocol replay and cannot supply a live signal-path reference.
No on-body procedure exists until the owner decides
where raw on-body captures are kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from fluctara.contracts.device_bench import Comparator, EvidenceTier
from fluctara.devices.bench.sources import SOURCES
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.neuro.brainflow_explore import EXPLORE_RATES

ACCEPTANCE_POLICY_ID = "fluctara.bench.acceptance"
ACCEPTANCE_POLICY_VERSION = 1
ADS1299_CLOCK_HZ = 2_048_000
ADS1299_SLOW_TEST_SIGNAL_HZ = Fraction(ADS1299_CLOCK_HZ, 2**21)


@dataclass(frozen=True)
class CheckSpec:
    """One check a procedure measures, with its cited limit when one exists.

    Attributes
    ----------
    check_id : str
        Check identifier, unique within the procedure.
    required : bool
        Whether the record verdict depends on the check.
    unit_ucum : str
        UCUM unit of the measured value.
    scale_exponent : int
        Decimal exponent of one integer step of the measured value.
    description : str
        What the check measures.
    comparator : Comparator | None
        The cited threshold: all three together, or none.
    limit : int | None
        The cited threshold: all three together, or none.
    source_id : str | None
        The cited threshold: all three together, or none.
    """

    check_id: str
    required: bool
    unit_ucum: str
    scale_exponent: int
    description: str
    comparator: Comparator | None = None
    limit: int | None = None
    source_id: str | None = None

    def __post_init__(self) -> None:
        """Refuse a partial threshold or one citing an unregistered source."""
        parts = (self.comparator, self.limit, self.source_id)
        if any(part is None for part in parts) and any(part is not None for part in parts):
            raise ValueError("a threshold needs comparator, limit and source together")
        if self.source_id is not None and self.source_id not in SOURCES:
            raise ValueError(f"unknown source {self.source_id!r}")


@dataclass(frozen=True)
class CounterSpec:
    """How a path's device counter maps to sample indices.

    Attributes
    ----------
    modulus : int
        Wrap modulus after division.
    divisor : int
        Raw counter steps per output sample.
    """

    modulus: int
    divisor: int


@dataclass(frozen=True)
class BenchProcedure:
    """A versioned bench procedure for a set of device paths and one tier.

    Attributes
    ----------
    procedure_id : str
        Identity cited by captures and records.
    version : int
        Identity cited by captures and records.
    title : str
        Short title.
    device_types : frozenset[DeviceType]
        The catalogue paths the procedure covers.
    transports : frozenset[DeviceTransport]
        The catalogue paths the procedure covers.
    tier : EvidenceTier
        The evidence tier.
    steps : tuple[str, ...]
        Operator steps, in order.
    rationale : tuple[str, ...]
        Why each limit is set or left measured only.
    checks : tuple[CheckSpec, ...]
        The checks.
    counter : CounterSpec | None
        Device counter mapping, when the path has one.
    test_signal_hz : Fraction | None
        Nominal test-signal frequency, when the procedure uses one.
    """

    procedure_id: str
    version: int
    title: str
    device_types: frozenset[DeviceType]
    transports: frozenset[DeviceTransport]
    tier: EvidenceTier
    steps: tuple[str, ...]
    rationale: tuple[str, ...]
    checks: tuple[CheckSpec, ...]
    counter: CounterSpec | None = None
    test_signal_hz: Fraction | None = None


_INFORMATIONAL = (
    CheckSpec(
        check_id="lost_samples",
        required=False,
        unit_ucum="1",
        scale_exponent=0,
        description="Samples the device counter says were produced but never received.",
    ),
    CheckSpec(
        check_id="arrival_jitter_p99_ns",
        required=False,
        unit_ucum="ns",
        scale_exponent=0,
        description="Nearest-rank p99 of packet arrival deviation from the declared clock.",
    ),
    CheckSpec(
        check_id="reconnect_recoveries",
        required=False,
        unit_ucum="1",
        scale_exponent=0,
        description="Connection outages that recovered during the capture.",
    ),
)


def _test_signal_procedure(
    device_type: DeviceType,
    *,
    procedure_id: str,
    title: str,
    rate_hz: int,
    rate_source: str,
    counter: CounterSpec,
) -> BenchProcedure:
    """Define an ADS1299 bench procedure using the slow test signal frequency."""
    return BenchProcedure(
        procedure_id=procedure_id,
        version=1,
        title=title,
        device_types=frozenset({device_type}),
        transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
        tier=EvidenceTier.SIGNAL_PATH,
        steps=(
            "Power the board from its battery pack; connect the USB radio dongle to the "
            "bench host.",
            "Open the BrainFlow path with the dongle's serial port and start a capture.",
            "Send the SDK command '-' to apply the 1x slow internal test signal to every channel.",
            "Record at least ten minutes without touching the board or its electrodes.",
            "Switch the board off and on once, reconnect, and record one more minute.",
            "Stop the capture, seal it and keep it with the unit's inventory record.",
        ),
        rationale=(
            "Declared rate: the documented stream rate of the board.",
            "Rate accuracy: the ADS1299 internal oscillator is specified to +-2.5 % over "
            "-40..85 C; the data rate and the test-signal frequency both derive from it.",
            "Test-signal frequency: CONFIG2 '00' pulses at fCLK / 2^21 = 0.9765625 Hz at the "
            "nominal 2.048 MHz clock.",
            "Flat channels: the SDK states that a working board shows the square wave on every "
            "channel, so a flat channel fails.",
            "Amplitude is measured only: the datasheet table gives +-1 / +-2 mV while its "
            "register map gives (VREFP - VREFN) / 2400, which is 1.875 mV at 4.5 V; the SDK's "
            "1855-1865 uVrms band is computed by the OpenBCI GUI, whose RMS method differs.",
            "Loss and jitter are measured only: the board reaches the dongle over an RFduino "
            "radio link, and acceptance policy v1 leaves radio-link limits to the first real "
            "captures.",
        ),
        checks=(
            CheckSpec(
                check_id="declared_rate_hz",
                required=True,
                unit_ucum="Hz",
                scale_exponent=0,
                description="Sampling rate the replayed frames declare.",
                comparator=Comparator.EQ,
                limit=rate_hz,
                source_id=rate_source,
            ),
            CheckSpec(
                check_id="rate_error_abs_ppb",
                required=True,
                unit_ucum="1",
                scale_exponent=-9,
                description="Absolute counter-based sampling-rate error against the declared rate.",
                comparator=Comparator.LE,
                limit=25_000_000,
                source_id="ti.ads1299.oscillator",
            ),
            CheckSpec(
                check_id="test_signal_frequency_error_abs_ppb",
                required=True,
                unit_ucum="1",
                scale_exponent=-9,
                description=(
                    "Largest absolute test-signal frequency error over the EEG channels against "
                    "fCLK / 2^21."
                ),
                comparator=Comparator.LE,
                limit=25_000_000,
                source_id="ti.ads1299.oscillator",
            ),
            CheckSpec(
                check_id="flatline_channels",
                required=True,
                unit_ucum="1",
                scale_exponent=0,
                description=(
                    "EEG channels whose values never change while the test signal is applied."
                ),
                comparator=Comparator.EQ,
                limit=0,
                source_id="openbci.cyton.test_signal",
            ),
            CheckSpec(
                check_id="test_signal_amplitude_uv",
                required=False,
                unit_ucum="uV",
                scale_exponent=-3,
                description="Median half peak-to-peak test-signal amplitude over the EEG channels.",
            ),
            *_INFORMATIONAL,
        ),
        counter=counter,
        test_signal_hz=ADS1299_SLOW_TEST_SIGNAL_HZ,
    )


def _implemented_paths() -> frozenset[tuple[DeviceType, DeviceTransport]]:
    """List device and transport pairs with an implemented but unqualified adapter."""
    return frozenset(
        (info.device_type, path.transport)
        for info in DEVICE_CATALOG.values()
        for path in info.paths
        if path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    )


_CYTON = _test_signal_procedure(
    DeviceType.OPENBCI_CYTON,
    procedure_id="bench.eeg.cyton.test_signal",
    title="OpenBCI Cyton ADS1299 internal test signal over BrainFlow",
    rate_hz=250,
    rate_source="openbci.cyton.sample_rate",
    counter=CounterSpec(modulus=256, divisor=1),
)
_CYTON_DAISY = _test_signal_procedure(
    DeviceType.OPENBCI_CYTON_DAISY,
    procedure_id="bench.eeg.cyton_daisy.test_signal",
    title="OpenBCI Cyton+Daisy ADS1299 internal test signal over BrainFlow",
    rate_hz=125,
    rate_source="openbci.cyton_daisy.sample_rate",
    counter=CounterSpec(modulus=128, divisor=2),
)
_MISSING_REFERENCE = (
    CheckSpec(
        check_id="signal_path_reference",
        required=True,
        unit_ucum="1",
        scale_exponent=0,
        description="A sourced signal-path reference; none exists for this path yet.",
    ),
)
_WITHOUT_REFERENCE = (*_MISSING_REFERENCE, *_INFORMATIONAL)


def _rate_checks(rate_hz: int, source_id: str) -> tuple[CheckSpec, ...]:
    """Require the cited rate and leave the independent signal reference unresolved."""
    return (
        CheckSpec(
            check_id="declared_rate_hz",
            required=True,
            unit_ucum="Hz",
            scale_exponent=0,
            description="Sampling rate the replayed frames declare.",
            comparator=Comparator.EQ,
            limit=rate_hz,
            source_id=source_id,
        ),
        *_WITHOUT_REFERENCE,
    )


_BRAINBIT = BenchProcedure(
    procedure_id="bench.eeg.brainbit.signal_path",
    version=1,
    title="BrainBit four-channel signal path over BrainFlow",
    device_types=frozenset({DeviceType.BRAINBIT, DeviceType.BRAINBIT_BLED}),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the headset off the body. Record the hardware revision, firmware and unit digest.",
        "For BrainBit use one discoverable headset on Windows or macOS. For BLED112 supply "
        "the dongle serial port and confirm the selected address.",
        "Capture ten minutes. Verify four EEG rows in T3, T4, O1, O2 order at 250 Hz. "
        "Check the marker separately from EEG.",
        "For the native driver check the last reported resistance and battery values. "
        "Exclude unreported samples. For BLED112 confirm the battery row was refused.",
        "Disconnect, reconnect the same device and record another minute. Seal the capture "
        "and compare the decoded content with its replay.",
    ),
    rationale=(
        "BrainBit describes the electrodes and sampling rate at "
        "https://sdk.brainbit.com/device-recommendation/ (retrieved 2026-12-24). "
        "These are layout checks. No amplitude or timing tolerance is established.",
    ),
    checks=_rate_checks(250, "brainbit.eeg.sample_rate"),
)


def _callibri_procedure(device: DeviceType, mode: str, rate_hz: int) -> BenchProcedure:
    """Keep each mutually exclusive mode tied to its driver and sampling rate."""
    return BenchProcedure(
        procedure_id=f"bench.{mode}.callibri.signal_path",
        version=1,
        title=f"Callibri Yellow {mode.upper()} signal path over BrainFlow",
        device_types=frozenset({device}),
        transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
        tier=EvidenceTier.SIGNAL_PATH,
        steps=(
            "Keep the unit off the body. Record its revision, firmware and unit digest. "
            "Use a single discoverable Callibri Yellow on Windows 10 or later or macOS.",
            f"Select {device.value} alone with the standard electrodes. Capture ten minutes. "
            f"Verify one {mode.upper()} channel at {rate_hz} Hz and a separate marker.",
            "Disconnect before changing mode. Reconnect in the same mode, capture another "
            "minute and compare each sealed recording with its replay.",
        ),
        rationale=(
            "BrainFlow configures a different rate per mode. A matching declared rate "
            "does not establish a signal amplitude or timing tolerance.",
        ),
        checks=_rate_checks(rate_hz, f"callibri.{mode}.sample_rate"),
    )


def _freeeeg_procedure(device: DeviceType) -> BenchProcedure:
    """Check the serial driver's physical inputs once, regardless of their ExG labels."""
    info = DEVICE_CATALOG[device]
    return BenchProcedure(
        procedure_id=f"bench.eeg.{device.value}.signal_path",
        version=1,
        title=f"{info.display_name} serial inputs over BrainFlow",
        device_types=frozenset({device}),
        transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
        tier=EvidenceTier.SIGNAL_PATH,
        steps=(
            "Keep the board off the body. Record the unit digest, hardware revision, firmware "
            "and input wiring. Select its local serial port.",
            f"Capture ten minutes at {info.sample_rate} Hz. Verify {len(info.eeg_channels)} "
            "distinct inputs in connector order. Count each input once across EEG, EMG and "
            "ECG. Exclude the marker and packet number.",
            "Check polarity and row order with a documented bench signal. Compare the packet "
            "counter across wraparound and record any gaps.",
            "Reconnect on the same port. Record one more minute, seal both sessions and "
            "compare their decoded samples with replay.",
        ),
        rationale=(
            "The driver reads a one-byte packet number and signed 24-bit inputs "
            "(BrainFlow 5.24.0, freeeeg/freeeeg.cpp:172-177). The descriptor supplies a "
            "nominal rate only. No amplitude tolerance is established.",
        ),
        checks=_rate_checks(info.sample_rate, f"{device.value}.sample_rate"),
        counter=CounterSpec(modulus=256, divisor=1),
    )


def _preset_checks(family: str, rates: tuple[tuple[str, int], ...]) -> tuple[CheckSpec, ...]:
    """Check each stream against its own rate in the board definitions."""
    return (
        *(
            CheckSpec(
                check_id=f"{preset}_rate_hz",
                required=True,
                unit_ucum="Hz",
                scale_exponent=0,
                description=f"Declared rate of the {preset} stream.",
                comparator=Comparator.EQ,
                limit=rate,
                source_id=f"{family}.{preset}.sample_rate",
            )
            for preset, rate in rates
        ),
        *_WITHOUT_REFERENCE,
    )


_MUSE_RATES = (("default", 256), ("auxiliary", 52))


_KNIGHT = BenchProcedure(
    procedure_id="bench.eeg.neuropawn_knight.signal_path",
    version=1,
    title="NeuroPawn Knight and Knight IMU over USB serial",
    device_types=frozenset({DeviceType.NEUROPAWN_KNIGHT, DeviceType.NEUROPAWN_KNIGHT_IMU}),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the board off the body. Record its digest, revision, firmware and port. "
        "Verify 125 Hz independently and check the actual packet length before selection. "
        "Use Knight for 21 bytes and Knight IMU for 57 bytes.",
        "Allow ten seconds for input setup within each capture. Verify all eight inputs "
        "at gain 12 with an isolated reference signal. Check polarity and channel order.",
        "Collect ten minutes after setup. Check counter wraparound, measure the rate on an "
        "independent clock and inspect both electrode status bytes in the raw capture.",
        "For IMU firmware, rotate the board about each axis. Check acceleration, angular "
        "velocity and magnetic field separately. Record an all-zero vector as unavailable.",
        "Reconnect, record another minute after startup, seal both sessions and compare "
        "the raw packets and channel units with replay.",
    ),
    rationale=(
        "A serial write does not confirm input activation. The host timestamp and the "
        "declared rate do not establish a device clock or an amplitude tolerance.",
    ),
    checks=_rate_checks(125, "knight.sample_rate"),
    counter=CounterSpec(modulus=256, divisor=1),
)


_MENTALAB = BenchProcedure(
    procedure_id="bench.eeg.mentalab.signal_path",
    version=1,
    title="Mentalab Explore and Explore+ over classic Bluetooth",
    device_types=frozenset(
        {
            DeviceType.MENTALAB_EXPLORE_4,
            DeviceType.MENTALAB_EXPLORE_8,
            DeviceType.MENTALAB_EXPLORE_PLUS_8,
            DeviceType.MENTALAB_EXPLORE_PLUS_32,
        }
    ),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the unit off the body. Record its digest, firmware, model and electrode "
        "assignments. Pair the classic Bluetooth interface and select the paired address.",
        "Confirm the full channel count and 250 Hz setting independently on the unit. "
        "Stop if the rate is unknown, 500 or 1000 Hz. Assign one role per electrode.",
        "Record ten minutes of ExG with an isolated reference input. Compare sample "
        "counts to elapsed time on an independent clock for each stream.",
        "Rotate each axis and change the light level. Check the separate 20 Hz motion "
        "and 1 Hz environment streams. Confirm the temperature is the device reading.",
        "Reconnect, record another minute, seal both captures and compare every stream "
        "to its replay. Record missing orientation or environment packets as absent.",
    ),
    rationale=(
        "The host interpolates timestamps between ExG packets. Each packet counter "
        "covers several samples. Neither establishes per-sample loss or a device clock.",
        "Rate checks compare frame declarations only. They cannot verify the device "
        "clock. No tolerance for signal amplitude or timing has been established.",
    ),
    checks=_preset_checks("mentalab", EXPLORE_RATES),
)


_MUSE_BLED = BenchProcedure(
    procedure_id="bench.eeg.muse_bled.signal_path",
    version=1,
    title="Muse S and Muse 2 EEG and motion via BLED112",
    device_types=frozenset({DeviceType.MUSE_S_BLED, DeviceType.MUSE_2_BLED}),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the headset off the body. Record its unit digest, model and firmware. "
        "Use one BLED112 dongle and one discoverable headset. Specify the serial port.",
        "Use the default p21 command for ten minutes. Check EEG channel order TP9, AF7, "
        "AF8, TP10 at 256 Hz and verify that the optical stream is absent.",
        "Rotate each axis and inspect the separate 52 Hz acceleration and rotation "
        "channels. Check markers on both streams.",
        "Reconnect, capture another minute, seal both sessions and compare each stream "
        "against its replay.",
    ),
    rationale=(
        "The packet number repeats across samples. It is not a per-sample loss counter. "
        "Arrival jitter uses EEG. No amplitude or timing tolerance has been established.",
    ),
    checks=_preset_checks("muse_bled", _MUSE_RATES),
)


_MUSE_2016 = BenchProcedure(
    procedure_id="bench.eeg.muse_2016.signal_path",
    version=1,
    title="Muse 2016 EEG and motion over BrainFlow",
    device_types=frozenset({DeviceType.MUSE_2016, DeviceType.MUSE_2016_BLED}),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the headset off the body. Record the unit digest, revision and firmware. "
        "Use local Bluetooth Low Energy or specify the BLED112 serial port.",
        "Capture ten minutes. Verify TP9, AF7, AF8 and TP10 in order at 256 Hz. "
        "Check the separate 52 Hz motion stream for three acceleration and three rotation axes.",
        "Rotate the headset about each axis and record the orientation. Check the markers "
        "on both streams. Expect no optical pulse samples.",
        "Reconnect using the same transport. Record another minute, seal each session "
        "and compare both decoded streams with replay.",
    ),
    rationale=(
        "The default and auxiliary streams can arrive in either order. Each must declare "
        "its own rate. Arrival jitter uses EEG only. No amplitude or timing tolerance "
        "has been established.",
    ),
    checks=_preset_checks("muse_2016", _MUSE_RATES),
)


_ENOPHONE = BenchProcedure(
    procedure_id="bench.eeg.enophone.signal_path",
    version=1,
    title="Enophone Bluetooth EEG over BrainFlow",
    device_types=frozenset({DeviceType.ENOPHONE}),
    transports=frozenset({DeviceTransport.BRAINFLOW_LOCAL}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Keep the headphones off the body. Record the hardware revision, firmware and unit "
        "digest. Pair locally and select the paired address, required on Linux.",
        "Capture ten minutes. Check EEG polarity and connector order A2, A1, C4, C3 with "
        "a documented bench signal. Verify 250 Hz and a separate marker.",
        "Inspect the packet number across the transition from 65535 to zero. Report missing "
        "samples separately from host arrival jitter.",
        "Reconnect to the same headphones, record another minute and seal both captures. "
        "Compare decoded content with replay. Keep pairing addresses out of shared logs.",
    ),
    rationale=(
        "BrainFlow 5.24.0 enophone/enophone.cpp:125-179 timestamps on the host and takes "
        "the packet number modulo 65536. No signal amplitude tolerance is established.",
    ),
    checks=_rate_checks(250, "enophone.sample_rate"),
    counter=CounterSpec(modulus=65536, divisor=1),
)


_CLOUD_IMPORT = BenchProcedure(
    procedure_id="bench.cloud.import",
    version=1,
    title="Saved OAuth records only, no live signal or hardware qualification",
    device_types=frozenset(
        {
            DeviceType.FITBIT,
            DeviceType.OURA_RING,
            DeviceType.WHOOP_BAND,
            DeviceType.WITHINGS,
            DeviceType.POLAR_H10,
            DeviceType.POLAR_VERITY,
        }
    ),
    transports=frozenset({DeviceTransport.CLOUD_OAUTH}),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Run only the replay for the selected provider, without account credentials.",
        "Fitbit: python -m fluctara.devices.bench.google_health --replay",
        "Oura Ring: python -m fluctara.devices.bench.oura --replay",
        "WHOOP Band: python -m fluctara.devices.bench.whoop --replay",
        "Polar AccessLink: python -m fluctara.devices.bench.polar --replay",
        "Withings: python -m fluctara.devices.bench.withings --replay",
        "Check the comparison against the synthetic reference. Do not submit the result "
        "as a device capture or hardware qualification.",
    ),
    rationale=(
        "Saved records cannot establish signal continuity, packet timing or device accuracy.",
    ),
    checks=_MISSING_REFERENCE,
)


_SPECIFIC = (
    _CYTON,
    _CYTON_DAISY,
    _BRAINBIT,
    _ENOPHONE,
    _KNIGHT,
    _MENTALAB,
    _MUSE_BLED,
    _MUSE_2016,
    _freeeeg_procedure(DeviceType.FREEEEG32),
    _freeeeg_procedure(DeviceType.FREEEEG128),
    _freeeeg_procedure(DeviceType.IRONBCI_32),
    _callibri_procedure(DeviceType.CALLIBRI_EEG, "eeg", 250),
    _callibri_procedure(DeviceType.CALLIBRI_EMG, "emg", 1000),
    _callibri_procedure(DeviceType.CALLIBRI_ECG, "ecg", 125),
    _CLOUD_IMPORT,
)
_REFERENCED = frozenset(
    (device, transport)
    for bench in _SPECIFIC
    for device in bench.device_types
    for transport in bench.transports
)
_UNREFERENCED_PATHS = sorted(
    _implemented_paths() - _REFERENCED, key=lambda path: (path[0].value, path[1].value)
)
_UNREFERENCED = BenchProcedure(
    procedure_id="bench.signal_path.unreferenced",
    version=1,
    title="Signal-path capture for paths without a sourced reference",
    device_types=frozenset(device for device, _ in _UNREFERENCED_PATHS),
    transports=frozenset(transport for _, transport in _UNREFERENCED_PATHS),
    tier=EvidenceTier.SIGNAL_PATH,
    steps=(
        "Connect the unit on its catalogued path and start a capture.",
        "Record at least ten minutes from the unit's own signal path.",
        "Disconnect and reconnect once, record one more minute, then seal the capture.",
    ),
    rationale=(
        "No primary source gives a signal-path reference for these paths in version 1, so the "
        "required reference check cannot be measured and the record stays incomplete.",
    ),
    checks=_WITHOUT_REFERENCE,
)

PROCEDURES: MappingProxyType[tuple[str, int], BenchProcedure] = MappingProxyType(
    {(bench.procedure_id, bench.version): bench for bench in (*_SPECIFIC, _UNREFERENCED)}
)


def procedure(procedure_id: str, version: int) -> BenchProcedure:
    """Return a procedure by identifier and version.

    Parameters
    ----------
    procedure_id : str
        Procedure identifier.
    version : int
        Procedure version.

    Returns
    -------
    BenchProcedure
        The procedure.

    Raises
    ------
    ValueError
        When no such procedure exists.
    """
    try:
        return PROCEDURES[(procedure_id, version)]
    except KeyError:
        raise ValueError(f"unknown procedure {procedure_id!r} version {version}") from None


def procedure_for(
    device_type: DeviceType,
    transport: DeviceTransport,
    tier: EvidenceTier,
) -> BenchProcedure:
    """Return the procedure covering one catalogue path and evidence tier.

    Parameters
    ----------
    device_type : DeviceType
        Catalogue device.
    transport : DeviceTransport
        Catalogue transport path.
    tier : EvidenceTier
        Evidence tier.

    Returns
    -------
    BenchProcedure
        The covering procedure.

    Raises
    ------
    ValueError
        When the path has no implemented adapter, or the tier is on-body.
    """
    if tier is EvidenceTier.ON_BODY:
        raise ValueError("no on_body procedure exists until the owner decides raw-capture custody")
    if (device_type, transport) not in _implemented_paths():
        raise ValueError(
            f"no adapter is implemented for {device_type.value} over {transport.value}"
        )
    for bench in _SPECIFIC:
        if device_type in bench.device_types and transport in bench.transports:
            return bench
    return _UNREFERENCED
