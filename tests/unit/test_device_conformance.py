# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Replay Conformance Tests
"""Real fixture adapter, pathology, lifecycle and receipt-integrity tests."""

from __future__ import annotations

import json
from collections.abc import Iterable
from itertools import repeat
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.contracts.capability import CapabilityDescriptor, DiscoveryEvent
from fluctara.contracts.conformance import (
    MAX_FRAMES,
    AdapterConformanceSuite,
    ExpectedOutcome,
    PathologyExpectation,
    PathologyKind,
    parse_conformance_contract,
)
from fluctara.contracts.delivery import DeliveryReceipt
from fluctara.contracts.frames import PrivacyClass, SampleLayout, SignalFrame
from fluctara.devices.conformance import (
    ConformanceAdapter,
    run_conformance_suite,
    suite_from_adapter,
    verify_conformance_receipt,
)
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    exact_sampling_rate,
    signal_frame_channels,
)

FIXTURE = Path("tests/fixtures/conformance_suite_v1.json")
EXPECTED_RECEIPT = "sha256:31bea4262b5f17ed8637c90f4d0f1502f5d520d2c24ade3d496eb776dbb09a0b"


def _suite() -> AdapterConformanceSuite:
    """Parse and return the reference v1 adapter conformance suite fixture."""
    suite = parse_conformance_contract(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(suite, AdapterConformanceSuite)
    return suite


class FixtureAdapter:
    """Concrete in-process plug-in over the shared vendor-neutral fixture."""

    def __init__(
        self, suite: AdapterConformanceSuite, *, frames: Iterable[SignalFrame] | None = None
    ) -> None:
        """Bind the adapter wrapper to a conformance suite fixture."""
        self._suite = suite
        self._frames = suite.frames if frames is None else frames

    @property
    def adapter_id(self) -> str:
        """Return the adapter identifier declared by the suite."""
        return self._suite.adapter_id

    @property
    def adapter_version(self) -> str:
        """Return the adapter version declared by the suite."""
        return self._suite.adapter_version

    def capability_descriptor(self) -> CapabilityDescriptor:
        """Return the fixture's capability descriptor."""
        return self._suite.capability

    def signal_frames(self) -> Iterable[SignalFrame]:
        """Return the fixture's recorded signal frames."""
        return self._frames

    def lifecycle_events(self) -> Iterable[DiscoveryEvent]:
        """Return the fixture's recorded discovery lifecycle events."""
        return self._suite.lifecycle_events

    def delivery_receipts(self) -> Iterable[DeliveryReceipt]:
        """Return the fixture's recorded delivery receipts."""
        return self._suite.delivery_receipts


def test_reference_suite_passes_deterministically() -> None:
    """The reference suite passes with an invariant receipt digest and expected outcomes."""
    first = run_conformance_suite(_suite())
    second = run_conformance_suite(_suite())
    assert first == second
    assert first.passed is True
    assert first.receipt_sha256 == EXPECTED_RECEIPT
    assert verify_conformance_receipt(first)
    assert [finding.observed_outcome for finding in first.findings] == [
        ExpectedOutcome.REJECTED,
        ExpectedOutcome.DETECTED,
        ExpectedOutcome.ACCEPTED_EXPLICIT,
        ExpectedOutcome.DETECTED,
        ExpectedOutcome.ACCEPTED_EXPLICIT,
    ]
    assert [finding.resulting_state for finding in first.lifecycle] == [
        "permission_lost",
        "disconnected",
        "present",
    ]
    assert "not_hardware_qualification" in first.qualification_boundary


def test_protocol_adapter_capture_reproduces_suite() -> None:
    """Capturing from a protocol-compliant adapter reproduces the reference suite exactly."""
    source = _suite()
    adapter = FixtureAdapter(source)
    assert isinstance(adapter, ConformanceAdapter)
    captured = suite_from_adapter(
        adapter,
        suite_id=source.suite_id,
        expectations=source.expectations,
    )
    assert captured == source
    assert run_conformance_suite(captured).passed


def test_receipt_verifier_rejects_mutated_digest() -> None:
    """Mutating a conformance receipt digest causes receipt verification to fail."""
    receipt = run_conformance_suite(_suite())
    changed = receipt.model_copy(update={"receipt_sha256": "sha256:" + ("0" * 64)})
    assert verify_conformance_receipt(changed) is False


def test_signal_frame_factory_is_exact_and_channel_major() -> None:
    """SignalFrameFactory emits exact rational rates and channel-major sample layouts."""
    factory = SignalFrameFactory(
        stream_id="fixture.stream",
        source_id="fixture.source",
        source_kind="replay.fixture",
        channels=[
            SignalChannel("left", "eeg.potential", "uV"),
            SignalChannel("right", "eeg.potential", "uV"),
        ],
        sample_rate_hz=256.0,
        epoch_id="fixture-epoch",
        simulated=True,
        privacy_class=PrivacyClass.RESEARCH_RESTRICTED,
        uncertainty_ns=0,
    )
    frame = factory.build([[1.0, 2.0], [3.0, 4.0]], ticks=0, sequence=1)
    assert frame.sampling_rate.numerator_hz == 256
    assert frame.sampling_rate.denominator == 1
    assert frame.source.simulated is True
    assert signal_frame_channels(frame) == [[1.0, 2.0], [3.0, 4.0]]


def test_signal_frame_factory_rejects_invalid_shape_and_rate() -> None:
    """SignalFrameFactory rejects empty channels, non-positive rates and jagged payloads."""
    with pytest.raises(ValueError, match="at least one channel"):
        SignalFrameFactory(
            stream_id="fixture.stream",
            source_id="fixture.source",
            source_kind="replay.fixture",
            channels=[],
            sample_rate_hz=256,
            epoch_id="fixture-epoch",
            simulated=True,
        )
    with pytest.raises(ValueError, match="positive"):
        exact_sampling_rate(0)

    factory = SignalFrameFactory(
        stream_id="fixture.stream",
        source_id="fixture.source",
        source_kind="replay.fixture",
        channels=[
            SignalChannel("left", "eeg.potential", "uV"),
            SignalChannel("right", "eeg.potential", "uV"),
        ],
        sample_rate_hz=256,
        epoch_id="fixture-epoch",
        simulated=True,
    )
    with pytest.raises(ValueError, match="payload count"):
        factory.build([[1.0]], ticks=0, sequence=1)
    with pytest.raises(ValueError, match="non-empty and equal length"):
        factory.build([[1.0], [2.0, 3.0]], ticks=0, sequence=1)
    with pytest.raises(ValueError, match="non-empty and equal length"):
        factory.build([[], []], ticks=0, sequence=1)


def test_signal_frame_channels_projects_sample_major_layout() -> None:
    """Sample-major signal frames project cleanly back to per-channel sample lists."""
    frame = _suite().frames[0]
    sample_major = frame.model_copy(
        update={
            "layout": SampleLayout.SAMPLE_MAJOR,
            "samples": frame.samples.model_copy(update={"values": [1.0, 3.0, 2.0, 4.0]}),
            "sample_count": 2,
        }
    )
    assert signal_frame_channels(sample_major) == [[1.0, 2.0], [3.0, 4.0]]


def test_receipt_only_actuator_suite_has_no_signal_pathologies() -> None:
    """A receipt-only actuator suite passes with empty signal findings and a receipt hash."""
    source = _suite()
    receipt_only = source.model_copy(update={"frames": (), "expectations": ()})
    parsed = AdapterConformanceSuite.model_validate(
        json.loads(receipt_only.model_dump_json(by_alias=True))
    )
    receipt = run_conformance_suite(parsed)
    assert receipt.passed is True
    assert receipt.findings == ()
    assert receipt.delivery_receipt_sha256


def test_duplicate_pathology_is_rejected() -> None:
    """Declaring the same pathology more than once fails suite validation."""
    source = _suite()
    duplicate = PathologyExpectation(
        scenario_id="pathology.duplicate",
        pathology=PathologyKind.CLOCK_RESET,
        expected_outcome=ExpectedOutcome.DETECTED,
    )
    payload = source.model_dump(mode="json", by_alias=True)
    payload["expectations"].append(duplicate.model_dump(mode="json"))
    with pytest.raises(ValueError, match="exactly once"):
        AdapterConformanceSuite.model_validate(payload)


def test_lifecycle_rejection_is_recorded_without_aborting_suite() -> None:
    """An invalid lifecycle transition is recorded as failed without aborting the suite."""
    payload = _suite().model_dump(mode="json", by_alias=True)
    payload["lifecycle_events"][0]["revision"] = 9
    suite = AdapterConformanceSuite.model_validate(payload)
    receipt = run_conformance_suite(suite)
    assert receipt.passed is False
    assert receipt.lifecycle[0].resulting_state == "transition_rejected"
    assert receipt.lifecycle[0].passed is False


def test_rate_drift_inside_declared_bounds_is_explicitly_accepted() -> None:
    """Rate drift within declared channel bounds resolves as explicitly accepted."""
    payload = _suite().model_dump(mode="json", by_alias=True)
    payload["capability"]["channels"][0]["rate"]["maximum_hz"] = 512.0
    rate_expectation = next(
        item for item in payload["expectations"] if item["pathology"] == "rate_drift"
    )
    rate_expectation["expected_outcome"] = "accepted_explicit"
    receipt = run_conformance_suite(AdapterConformanceSuite.model_validate(payload))
    finding = next(item for item in receipt.findings if item.pathology is PathologyKind.RATE_DRIFT)
    assert finding.observed_outcome is ExpectedOutcome.ACCEPTED_EXPLICIT
    assert finding.passed


def test_reorder_handles_short_and_already_ordered_reversed_streams() -> None:
    """Reorder checks detect short streams and accept reversed streams that stay ordered."""
    payload = _suite().model_dump(mode="json", by_alias=True)
    payload["frames"] = payload["frames"][:1]
    short_receipt = run_conformance_suite(AdapterConformanceSuite.model_validate(payload))
    short_finding = next(
        item for item in short_receipt.findings if item.pathology is PathologyKind.REORDER
    )
    assert short_finding.observed_outcome is ExpectedOutcome.DETECTED
    assert "too few frames" in short_finding.detail

    payload = _suite().model_dump(mode="json", by_alias=True)
    payload["frames"].reverse()
    reorder_expectation = next(
        item for item in payload["expectations"] if item["pathology"] == "reorder"
    )
    reorder_expectation["expected_outcome"] = "accepted_explicit"
    reversed_receipt = run_conformance_suite(AdapterConformanceSuite.model_validate(payload))
    reversed_finding = next(
        item for item in reversed_receipt.findings if item.pathology is PathologyKind.REORDER
    )
    assert reversed_finding.observed_outcome is ExpectedOutcome.ACCEPTED_EXPLICIT


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("short", "signal payload shape mismatch"),
        ("nan", "floating samples must be finite"),
        ("boolean", "boolean is not a numeric sample"),
        ("authority", "source simulated flag"),
        ("no scenarios", "each required pathology exactly once"),
        ("no frames", "receipt-only suites cannot declare signal pathologies"),
    ],
)
def test_runner_rechecks_the_suite_before_issuing_a_receipt(damage: str, reason: str) -> None:
    """A parsed model can change before replay, including a later frame's values."""
    suite = _suite()
    later = suite.frames[1]
    match damage:
        case "short":
            later.samples.values.pop()
        case "nan":
            later.samples.values[1] = float("nan")
        case "boolean":
            later.samples.values[1] = True
        case "authority":
            later.source.simulated = False
        case "no scenarios":
            suite.expectations = ()
        case "no frames":
            suite.frames = ()

    with pytest.raises(ValidationError, match=reason):
        run_conformance_suite(suite)


def test_capture_freezes_each_signal_before_requesting_the_next() -> None:
    """The adapter may fill a single sample buffer with each successive block."""
    source = _suite()

    def frames() -> Iterable[SignalFrame]:
        """Read both real fixture blocks through the same list of samples."""
        buffer: list[int | float] = []
        for frame in source.frames:
            buffer[:] = frame.samples.values
            frame.samples.values = buffer
            yield frame

    captured = suite_from_adapter(
        FixtureAdapter(source, frames=frames()),
        suite_id=source.suite_id,
        expectations=source.expectations,
    )
    assert source.frames[0].samples.values is source.frames[1].samples.values
    assert captured == _suite()
    assert run_conformance_suite(captured).receipt_sha256 == EXPECTED_RECEIPT


def test_oversized_capture_stops_at_the_first_excess_frame() -> None:
    """Refuse the capture before consuming the rest of a long or continuous source."""
    source = _suite()
    frames = repeat(source.frames[0], MAX_FRAMES + 2)
    with pytest.raises(ValidationError) as exc:
        suite_from_adapter(
            FixtureAdapter(source, frames=frames),
            suite_id=source.suite_id,
            expectations=source.expectations,
        )
    assert any(
        error["loc"] == ("frames",) and error["type"] == "too_long"
        for error in exc.value.errors(include_input=False)
    )
    assert next(frames) is source.frames[0]


def test_capture_owns_validated_frames_independent_of_the_adapter() -> None:
    """A later change to the adapter cannot rewrite a captured suite."""
    source = _suite()
    adapter = FixtureAdapter(source)
    captured = suite_from_adapter(
        adapter, suite_id=source.suite_id, expectations=source.expectations
    )
    source.frames[1].samples.values[0] = float("nan")
    assert captured == _suite()
    assert run_conformance_suite(captured).receipt_sha256 == EXPECTED_RECEIPT
    with pytest.raises(ValidationError, match="floating samples must be finite"):
        suite_from_adapter(adapter, suite_id=source.suite_id, expectations=source.expectations)


@pytest.mark.parametrize("encoding", ["float32", "float64", "int16", "int32"])
def test_unexpected_corruption_decision_fails_the_receipt(encoding: str) -> None:
    """A real rejection cannot satisfy an expectation of detection alone."""
    payload = _suite().model_dump(mode="json", by_alias=True)
    first = payload["frames"][0]["samples"]
    first["encoding"] = encoding
    first["values"] = list(range(len(first["values"])))
    expectation = next(e for e in payload["expectations"] if e["pathology"] == "corrupt_payload")
    expectation["expected_outcome"] = "detected"
    suite = AdapterConformanceSuite.model_validate(payload)
    receipt = run_conformance_suite(suite)
    corrupt = next(f for f in receipt.findings if f.pathology is PathologyKind.CORRUPT_PAYLOAD)
    assert corrupt.observed_outcome is ExpectedOutcome.REJECTED
    assert not corrupt.passed and not receipt.passed
    assert all(
        f.passed for f in receipt.findings if f.pathology is not PathologyKind.CORRUPT_PAYLOAD
    )
    assert verify_conformance_receipt(receipt)
    assert suite.frames[0].samples.values == first["values"]


@pytest.mark.parametrize(
    ("first", "second", "new_epoch", "ordered"),
    [
        (1, 2, True, True),
        (None, 2, False, True),
        (1, None, False, True),
        (1, 2, False, False),
        (2, 2, False, False),
        (2, 1, False, True),
    ],
)
def test_reorder_at_equal_ticks_uses_sequence_only_in_one_epoch(
    first: int | None, second: int | None, new_epoch: bool, ordered: bool
) -> None:
    """Inspect the public reorder finding when reversing two simultaneous frames."""
    suite = _suite()
    earlier, later = suite.frames
    later.time.ticks = earlier.time.ticks
    earlier.time.sequence = first
    later.time.sequence = second
    if new_epoch:
        later.time.epoch_id = "another-epoch"
    expected = ExpectedOutcome.ACCEPTED_EXPLICIT if ordered else ExpectedOutcome.DETECTED
    receipt = run_conformance_suite(suite)
    finding = next(f for f in receipt.findings if f.pathology is PathologyKind.REORDER)
    assert finding.observed_outcome is expected
    assert finding.passed is (not ordered)
    assert verify_conformance_receipt(receipt)


def test_unrepresentable_reset_cannot_issue_a_receipt() -> None:
    """The explicit reset needs another sequence number within the wire limit."""
    suite = _suite()
    suite.frames[0].time.sequence = 2**64 - 1
    with pytest.raises(ValidationError, match="sequence"):
        run_conformance_suite(suite)
