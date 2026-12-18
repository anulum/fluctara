# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device privacy adapter tests
"""Credential-safe export and owner-scoped revocation for device state."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

from fluctara.devices.wearables_compat import WearablesCompatibilityService
from fluctara.privacy.adapters import DeviceRightsAdapter
from fluctara.privacy.rights import ComponentStatus, RightsOperation


def _seed(service: WearablesCompatibilityService, subject: str) -> None:
    # The seed plants stand-ins of the wrong types on purpose, carrying secrets the export
    # must never read; they go in through the instance dictionary, which is untyped.
    state = vars(service)
    apple_watch = vars(service.apple_watch)
    apple_watch["_adapters"][subject] = SimpleNamespace(oauth_token="apple-secret")
    apple_watch["_devices"][subject] = [SimpleNamespace(device_id="private-device-id")]
    apple_watch["_sessions"][f"session-{subject}"] = SimpleNamespace(user_id=subject)
    apple_watch["_samples"][subject] = {"heart_rate": [{"value": 72.0}]}
    vars(service.garmin_whoop)["_records"][subject] = {
        "GARMIN": SimpleNamespace(provider="GARMIN", access_token="garmin-secret")
    }
    vars(service.huawei)["_records"][subject] = SimpleNamespace(access_token="huawei-secret")
    vars(service.emotibit)["_records"][subject] = SimpleNamespace(device_secret="emotibit-secret")
    terra = service.terra_connect_simulated(subject, "OURA")["user"]
    state["_terra_webhooks"][terra["user_id"]] = [{"heart_rate": 70}]


def _getter(service: WearablesCompatibilityService) -> Callable[[], WearablesCompatibilityService]:
    return lambda: service


def test_export_contains_only_controlled_metadata_and_counts() -> None:
    """Access export holds controlled metadata and counts, never provider values."""
    service = WearablesCompatibilityService()
    _seed(service, "owner")

    result = DeviceRightsAdapter(lambda: service).process(
        RightsOperation.ACCESS,
        "owner",
        "job-a",
    )
    assert result.status == ComponentStatus.COMPLETED
    assert result.record_count == 9
    artifact = cast(dict[str, Any], result.artifact)
    assert artifact["providers"] == [
        "APPLE",
        "EMOTIBIT",
        "GARMIN",
        "HUAWEI",
        "OURA",
    ]
    rendered = str(artifact)
    assert "secret" not in rendered
    assert "private-device-id" not in rendered
    assert artifact["apple_samples"]["heart_rate"] == [{"value": 72.0}]


def test_erasure_revokes_only_the_authenticated_subject_and_is_idempotent() -> None:
    """Erasure removes only the subject's records and repeats safely."""
    service = WearablesCompatibilityService()
    _seed(service, "owner")
    _seed(service, "other")
    adapter = DeviceRightsAdapter(lambda: service)

    first = adapter.process(RightsOperation.ERASURE, "owner", "job-a")
    assert first.status == ComponentStatus.DELAYED
    assert first.action_code == "device.local_purge_provider_reconciliation_required"
    assert first.next_review_at == "provider_contract_or_token_expiry"
    assert service.rights_process("access", "owner", "probe")["record_count"] == 0
    assert service.rights_process("access", "other", "probe")["record_count"] == 9

    replay = adapter.process(RightsOperation.ERASURE, "owner", "job-a")
    assert replay.status == ComponentStatus.NOT_APPLICABLE
    assert replay.action_code == "device.no_subject_state"


def test_withdrawal_restriction_and_objection_stop_future_device_collection() -> None:
    """Withdrawal, restriction and objection stop further device collection."""
    for operation in (
        RightsOperation.WITHDRAWAL,
        RightsOperation.RESTRICTION,
        RightsOperation.OBJECTION,
    ):
        service = WearablesCompatibilityService()
        _seed(service, "owner")
        result = DeviceRightsAdapter(_getter(service)).process(operation, "owner", "job-a")
        assert result.status == ComponentStatus.DELAYED
        assert service.rights_process("access", "owner", "probe")["record_count"] == 0


def test_unsupported_rights_operations_leave_device_state_untouched() -> None:
    """Rectification and other operations are not applicable and remove nothing."""
    service = WearablesCompatibilityService()
    _seed(service, "owner")
    result = service.rights_process("rectification", "owner", "job-a")
    assert result == {
        "status": "not_applicable",
        "action_code": "device.operation_not_supported",
        "record_count": 9,
    }
    assert service.rights_process("access", "owner", "probe")["record_count"] == 9
