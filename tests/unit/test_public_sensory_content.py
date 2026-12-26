# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory qualification records
"""Cross-check public hardware records against the full device catalogue."""

from dataclasses import replace

from tools.public_sensory_content import QualificationRecord, hardware_boundary_text
from tools.public_sensory_guide import resolve_qualification

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus


def test_only_implemented_physical_adapters_can_use_a_bench_record() -> None:
    """Use synthetic record metadata on every device, including imports and test signals."""
    fixture = QualificationRecord(
        unit_received_date="2026-12-04",
        record_url="/reliability/#fixture",
        qualified=True,
        evidence_sha256="a" * 64,
    )
    imports = {DeviceType.FITBIT, DeviceType.OURA_RING, DeviceType.WHOOP_BAND, DeviceType.WITHINGS}
    for device, info in DEVICE_CATALOG.items():
        eligible = (
            info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            and device not in imports
        )
        assert fixture.qualifies(info) is eligible
        assert (resolve_qualification(info, {device: fixture})["rung"] == 4) is eligible
        assert not replace(fixture, qualified=False).qualifies(info)
        assert not replace(fixture, record_url=None).qualifies(info)
        assert not replace(fixture, evidence_sha256=None).qualifies(info)


def test_the_boundary_notice_changes_only_for_qualified_hardware() -> None:
    """Keep the non-medical boundary independent of the hardware record."""
    record = QualificationRecord(
        record_url="/reliability/#fixture", qualified=True, evidence_sha256="5" * 64
    )
    for records in (
        {},
        {DeviceType.FITBIT: record},
        {DeviceType.POLAR_H10: replace(record, qualified=False)},
    ):
        assert "No physical device has been verified yet." in hardware_boundary_text(records)
    notice = hardware_boundary_text({DeviceType.POLAR_H10: record})
    assert "No physical device has been verified yet." not in notice
    assert "not a medical device" in notice
