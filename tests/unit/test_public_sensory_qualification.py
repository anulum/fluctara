# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory qualification records
"""Exercise qualification through the published device ladder and real catalogue."""

from dataclasses import replace

from tools.public_sensory_guide import resolve_qualification
from tools.public_sensory_qualification import QualificationRecord

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType


def test_unusable_receipt_cannot_claim_possession() -> None:
    """A receipt has to be an actual calendar date in the body-map wire format."""
    device = DeviceType.POLAR_H10
    info = DEVICE_CATALOG[device]
    for invalid in ("", "20260203", "2026-02-29", "2026-13-05", "2026-W04-2"):
        row = resolve_qualification(info, {device: QualificationRecord(unit_received_date=invalid)})
        assert row["unit_received_date"] is None
        assert row["rung"] == 1
    record = QualificationRecord(unit_received_date="2024-02-29")
    assert resolve_qualification(info, {device: record})["rung"] == 2


def test_unusable_measurements_cannot_publish_as_verified() -> None:
    """Optional bench values must be physically possible when a record supplies them."""
    device = DeviceType.POLAR_H10
    info = DEVICE_CATALOG[device]
    valid = QualificationRecord(
        record_url="/reliability/#example",
        qualified=True,
        evidence_sha256="f" * 64,
        latency_p50_ms=25,
        latency_p99_ms=25,
        jitter_ms=0,
        packet_loss_pct=0.5,
    )
    assert valid.qualifies(info)
    for invalid in (
        replace(valid, latency_p50_ms=26),
        replace(valid, latency_p50_ms=-1),
        replace(valid, latency_p99_ms=float("inf")),
        replace(valid, packet_loss_pct=100.1),
        replace(valid, packet_loss_pct=float("nan")),
        replace(valid, jitter_ms=False),
        replace(valid, tested_environment="  "),
        replace(valid, firmware_version=""),
    ):
        assert resolve_qualification(info, {device: invalid})["rung"] == 3
        assert not invalid.qualifies(info)


def test_malformed_public_reference_cannot_upgrade_a_receipt() -> None:
    """Refuse malformed hosts, ports and control characters before displaying a record."""
    device = DeviceType.POLAR_H10
    for link in (
        "https://example.invalid:unknown/record",
        "https://[invalid",
        "https://example.invalid:65536/",
        "https://owner@example.invalid/",
        "/reports/\x00/device",
    ):
        record = QualificationRecord(unit_received_date="2026-02-03", record_url=link)
        assert resolve_qualification(DEVICE_CATALOG[device], {device: record})["rung"] == 2
        assert record.published_url is None


def test_supplied_results_respect_published_device_limits() -> None:
    """Compare two real adapter categories at and above each published bench limit."""
    heart = DEVICE_CATALOG[DeviceType.POLAR_H10]
    brain = DEVICE_CATALOG[DeviceType.MUSE_2]
    heart_record = QualificationRecord(
        record_url="/reliability/#bench",
        qualified=True,
        evidence_sha256="c" * 64,
        latency_p99_ms=150,
        jitter_ms=5,
        packet_loss_pct=0.5,
    )
    assert heart_record.qualifies(heart)
    assert not heart_record.qualifies(brain)
    eeg_record = replace(heart_record, latency_p99_ms=40, jitter_ms=2, packet_loss_pct=0.1)
    assert eeg_record.qualifies(brain)
    for over in (
        replace(eeg_record, latency_p99_ms=40.1),
        replace(eeg_record, latency_p99_ms=None, latency_p50_ms=40.1),
        replace(eeg_record, jitter_ms=2.1),
        replace(eeg_record, packet_loss_pct=0.11),
    ):
        assert over.qualifies(heart)
        assert not over.qualifies(brain)
        assert resolve_qualification(brain, {DeviceType.MUSE_2: over})["rung"] == 3
