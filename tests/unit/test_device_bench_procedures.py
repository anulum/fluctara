# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Procedure Registry Tests
"""Procedure registry tests: cited thresholds, path resolution and refusals."""

from __future__ import annotations

import pytest

from fluctara.contracts.device_bench import Comparator, EvidenceTier
from fluctara.devices.bench.procedures import (
    PROCEDURES,
    CheckSpec,
    procedure,
    procedure_for,
)
from fluctara.devices.bench.sources import SOURCES
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)


def test_every_threshold_cites_a_registered_source() -> None:
    """Every threshold cites a registered source."""
    for bench in PROCEDURES.values():
        for check in bench.checks:
            if check.comparator is not None:
                assert check.source_id in SOURCES, (bench.procedure_id, check.check_id)


def test_a_threshold_needs_comparator_limit_and_source_together() -> None:
    """A threshold needs comparator limit and source together."""
    with pytest.raises(ValueError, match="together"):
        CheckSpec(
            check_id="partial",
            required=True,
            unit_ucum="Hz",
            scale_exponent=0,
            description="Comparator without a limit or source.",
            comparator=Comparator.EQ,
        )
    with pytest.raises(ValueError, match="unknown source"):
        CheckSpec(
            check_id="uncited",
            required=True,
            unit_ucum="Hz",
            scale_exponent=0,
            description="A source that is not registered.",
            comparator=Comparator.EQ,
            limit=1,
            source_id="nowhere.document",
        )


def test_cyton_and_daisy_resolve_to_their_test_signal_procedures() -> None:
    """Cyton and daisy resolve to their test signal procedures."""
    cyton = procedure_for(
        DeviceType.OPENBCI_CYTON, DeviceTransport.BRAINFLOW_LOCAL, EvidenceTier.SIGNAL_PATH
    )
    daisy = procedure_for(
        DeviceType.OPENBCI_CYTON_DAISY, DeviceTransport.BRAINFLOW_LOCAL, EvidenceTier.SIGNAL_PATH
    )
    assert cyton.procedure_id == "bench.eeg.cyton.test_signal"
    assert daisy.procedure_id == "bench.eeg.cyton_daisy.test_signal"
    required = {check.check_id: check for check in cyton.checks if check.required}
    assert set(required) == {
        "declared_rate_hz",
        "rate_error_abs_ppb",
        "test_signal_frequency_error_abs_ppb",
        "flatline_channels",
    }
    assert all(check.comparator is not None for check in required.values())
    # Documented rates: Cyton 250 Hz, Cyton+Daisy 125 Hz (OpenBCI documentation).
    assert required["declared_rate_hz"].limit == 250
    daisy_rate = next(check for check in daisy.checks if check.check_id == "declared_rate_hz")
    assert daisy_rate.limit == 125
    # ADS1299 internal oscillator: +-2.5 % over -40..85 C = 25_000_000 ppb.
    assert required["rate_error_abs_ppb"].limit == 25_000_000


def test_other_implemented_paths_cannot_pass_without_a_sourced_reference() -> None:
    """Other implemented paths cannot pass without a sourced reference."""
    muse = procedure_for(
        DeviceType.MUSE_2, DeviceTransport.BRAINFLOW_LOCAL, EvidenceTier.SIGNAL_PATH
    )
    assert muse.procedure_id == "bench.signal_path.unreferenced"
    required = [check for check in muse.checks if check.required]
    assert [check.check_id for check in required] == ["signal_path_reference"]
    assert required[0].comparator is None


def test_every_implemented_catalogue_path_resolves_to_a_procedure() -> None:
    """Every implemented catalogue path resolves to a procedure."""
    paths = [
        (info.device_type, path.transport)
        for info in DEVICE_CATALOG.values()
        for path in info.paths
        if path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    ]
    assert len(paths) == 48
    for device_type, transport in paths:
        resolved = procedure_for(device_type, transport, EvidenceTier.SIGNAL_PATH)
        assert device_type in resolved.device_types
        assert transport in resolved.transports
        if transport is DeviceTransport.CLOUD_OAUTH:
            assert resolved.procedure_id == "bench.cloud.import"
            module = {
                DeviceType.FITBIT: "google_health",
                DeviceType.POLAR_H10: "polar",
                DeviceType.POLAR_VERITY: "polar",
                DeviceType.OURA_RING: "oura",
                DeviceType.WHOOP_BAND: "whoop",
                DeviceType.WITHINGS: "withings",
            }[device_type]
            command = f"python -m fluctara.devices.bench.{module} --replay"
            assert any(step.endswith(command) for step in resolved.steps)


def test_paths_without_an_adapter_and_the_on_body_tier_are_refused() -> None:
    """Paths without an adapter and the on-body tier are refused."""
    with pytest.raises(ValueError, match="no adapter is implemented"):
        procedure_for(
            DeviceType.EMOTIV_EPOC_X, DeviceTransport.EMOTIV_CORTEX_LOCAL, EvidenceTier.SIGNAL_PATH
        )
    with pytest.raises(ValueError, match="no on_body procedure"):
        procedure_for(
            DeviceType.OPENBCI_CYTON, DeviceTransport.BRAINFLOW_LOCAL, EvidenceTier.ON_BODY
        )


def test_procedures_are_looked_up_by_id_and_version() -> None:
    """Procedures are looked up by id and version."""
    assert procedure("bench.eeg.cyton.test_signal", 1).version == 1
    with pytest.raises(ValueError, match="unknown procedure"):
        procedure("bench.eeg.cyton.test_signal", 2)
