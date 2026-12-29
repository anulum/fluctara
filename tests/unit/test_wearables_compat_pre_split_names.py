# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pre-split names of the wearables compatibility surface
"""The pre-split public names of the wearables compatibility surface still work.

The single service was split into one bridge per provider. Its old method names stay as
aliases on :class:`WearablesCompatibilityService`, and the old module-level names stay
importable from both modules. Two services run the same script, one through the aliases
and one through the bridges. Their answers, or the errors they raise, must match once
timestamps and generated identifiers are blanked.
"""

from __future__ import annotations

import asyncio
import inspect
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from fluctara.api.v1 import wearablescompat as routes
from fluctara.api.v1.wearablescompat import apple_watch as apple_routes
from fluctara.api.v1.wearablescompat import terra as terra_routes
from fluctara.devices import wearables_compat
from fluctara.devices.wearables_compat import WearablesCompatibilityService
from fluctara.devices.wearables_compat_bridges import terra as terra_bridge

_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(\+00:00|Z)?")
_HEX_RUN = re.compile(r"[0-9a-f]{8,}")
_PROVIDER_PREFIXES = ("apple_", "wearable_", "huawei_", "emotibit_", "dexcom_", "terra_")


def _blank(value: Any) -> Any:
    """Blank timestamps, durations and generated identifiers so two runs compare."""
    if isinstance(value, dict):
        # A session's duration is the wall time since it started, so it differs between runs.
        return {
            key: "<duration>" if key == "duration_seconds" else _blank(nested)
            for key, nested in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_blank(item) for item in value]
    if isinstance(value, str):
        return _HEX_RUN.sub("<id>", _TIMESTAMP.sub("<time>", value))
    return value


def _outcome(call: Callable[[], Any]) -> Any:
    """Return the call's blanked result, or its error type and message."""
    try:
        result = call()
    except Exception as exc:  # the refusals are part of what is compared
        return ("raised", type(exc).__name__, _blank(str(exc)))
    if inspect.iscoroutine(result):
        result = asyncio.run(result)
    return _blank(result)


def _script(service: WearablesCompatibilityService, via_alias: bool) -> tuple[list[Any], set[str]]:
    """Run every provider operation once, by its pre-split name or on its bridge."""
    used: set[str] = set()
    outcomes: list[Any] = []

    def run(alias: str, bridge: str, method: str, *args: Any, **kwargs: Any) -> Any:
        used.add(alias)
        target = getattr(service, alias) if via_alias else getattr(getattr(service, bridge), method)
        outcome = _outcome(lambda: target(*args, **kwargs))
        outcomes.append((alias, outcome))
        return outcome

    user = "pre-split-owner"
    today = datetime.now(UTC).date()

    run("apple_status", "apple_watch", "status")
    run("apple_register_device", "apple_watch", "register_device", user, {"device_id": "aw1"})
    run("apple_connect_simulated", "apple_watch", "connect_simulated", user)
    run("apple_get_devices", "apple_watch", "get_devices", user)
    started = service.apple_watch.start_session(user, "aw1", "meditation")
    session_id = started["session_id"]
    run("apple_start_session", "apple_watch", "start_session", user, "aw1", "breathing")
    run("apple_push_data", "apple_watch", "push_data", user, "hrv", [{"rr_ms": 820.0}])
    run("apple_sync_healthkit", "apple_watch", "sync_healthkit", user, 7)
    run("apple_daily_summary", "apple_watch", "daily_summary", user, today)
    run("apple_get_session_state", "apple_watch", "get_session_state", user, session_id)
    run("apple_stop_session", "apple_watch", "stop_session", user, session_id)

    run("wearable_status", "garmin_whoop", "status")
    run("wearable_connect_simulated", "garmin_whoop", "connect_simulated", user, "garmin")
    service.garmin_whoop.connect_simulated(user, "whoop")
    run("wearable_connection_status", "garmin_whoop", "connection_status", user)
    for name in ("stress", "recovery", "sleep", "activity", "strain"):
        run(f"wearable_{name}", "garmin_whoop", name, user, 3)
    run("wearable_readiness", "garmin_whoop", "readiness", user)
    run("wearable_auth_url", "garmin_whoop", "auth_url", user, "garmin", "https://app/cb")
    run(
        "wearable_complete_auth",
        "garmin_whoop",
        "complete_auth",
        user,
        "whoop",
        "code",
        "https://app/cb",
        "state",
    )

    run("huawei_status", "huawei", "status")
    run("huawei_connect_simulated", "huawei", "connect_simulated", user, "watch_gt4")
    run("huawei_connection_status", "huawei", "connection_status", user)
    for name in ("heart_rate", "hrv", "stress", "spo2", "sleep", "activity", "workouts"):
        run(f"huawei_{name}", "huawei", name, user, 2)
    run("huawei_daily_summary", "huawei", "daily_summary", user)
    run("huawei_auth_url", "huawei", "auth_url", user, "https://app/cb")
    run("huawei_complete_auth", "huawei", "complete_auth", user, "code", "https://app/cb", "s")
    run("huawei_disconnect", "huawei", "disconnect", user)

    run("emotibit_discover", "emotibit", "discover")
    run("emotibit_connect_simulated", "emotibit", "connect_simulated", user)
    run("emotibit_status", "emotibit", "status", user)
    run("emotibit_start_streaming", "emotibit", "start_streaming", user)
    run("emotibit_snapshot", "emotibit", "snapshot", user)
    for name, window in (
        ("snapshots", 60),
        ("ppg", 60),
        ("eda", 60),
        ("heart_rate", 60),
        ("stress", 60),
    ):
        run(f"emotibit_{name}", "emotibit", name, user, window)
    run("emotibit_stop_streaming", "emotibit", "stop_streaming", user)
    run("emotibit_disconnect", "emotibit", "disconnect", user)

    run("dexcom_status", "dexcom", "status", user)
    run("dexcom_connect", "dexcom", "connect", user)
    run("dexcom_disconnect", "dexcom", "disconnect", user)
    run("dexcom_current", "dexcom", "current", user)
    run("dexcom_readings", "dexcom", "readings", user, 6)
    run("dexcom_start_polling", "dexcom", "start_polling", user, 300)
    run("dexcom_stop_polling", "dexcom", "stop_polling", user)

    run("terra_status", "terra", "status")
    run("terra_providers", "terra", "providers")
    run("terra_generate_widget", "terra", "generate_widget", user, None, None, None)
    terra_user = service.terra.connect_simulated(user, "GARMIN")["user"]["user_id"]
    run("terra_connect_simulated", "terra", "connect_simulated", user, "OURA")
    run("terra_users", "terra", "users", user)
    start, end = date(2026, 1, 1), date(2026, 1, 2)
    for alias, method in (
        ("terra_sleep", "sleep"),
        ("terra_daily", "daily"),
        ("terra_activity", "activity"),
        ("terra_body", "body_data"),
        ("terra_nutrition", "nutrition"),
        ("terra_comprehensive", "comprehensive"),
    ):
        run(alias, "terra", method, user, terra_user, start, end)
    run("terra_process_webhook", "terra", "process_webhook", '{"type": "ping"}', "unsigned")
    run("terra_disconnect_user", "terra", "disconnect_user", user, terra_user)
    return outcomes, used


def test_every_pre_split_method_answers_as_its_bridge_does() -> None:
    """Compare every alias and bridge on the same UTC day, including their refusals."""
    # The simulator seeds values from the day, so even the readings can differ at midnight.
    # Select a comparable pair by date alone, before examining either set of answers.
    for _ in range(2):
        day = datetime.now(UTC).date()
        through_aliases, used = _script(WearablesCompatibilityService(), via_alias=True)
        through_bridges, compared = _script(WearablesCompatibilityService(), via_alias=False)
        if datetime.now(UTC).date() == day:
            break
    else:
        raise AssertionError("Could not observe the two wearable interfaces on one UTC day")

    assert used == compared
    assert through_aliases == through_bridges
    refused = [
        name
        for name, outcome in through_aliases
        if isinstance(outcome, tuple) and outcome[0] == "raised"
    ]
    assert len(refused) < len(through_aliases) // 2, "most operations must succeed"

    aliases = {
        name
        for name, member in inspect.getmembers(WearablesCompatibilityService, inspect.isfunction)
        if name.startswith(_PROVIDER_PREFIXES)
    }
    assert len(aliases) == 67
    assert used == aliases


def test_pre_split_module_names_are_the_bridge_objects() -> None:
    """The module-level names importable before the split are the bridges' own objects."""
    assert wearables_compat.TERRA_SIGNATURE_TOLERANCE_S is terra_bridge.TERRA_SIGNATURE_TOLERANCE_S
    assert wearables_compat.reset_terra_replay_cache is terra_bridge.reset_terra_replay_cache
    assert wearables_compat.WebhookConfigurationError is terra_bridge.WebhookConfigurationError
    assert wearables_compat.TerraUserRecord is terra_bridge.TerraUserRecord
    for name in wearables_compat.__all__:
        assert hasattr(wearables_compat, name), name
    for name in routes.__all__:
        assert hasattr(routes, name), name
    assert routes.register_device is apple_routes.register_device
    assert routes.handle_terra_webhook is terra_routes.handle_terra_webhook
    assert routes.TerraWebhookRequest is terra_routes.TerraWebhookRequest


def test_status_aliases_keep_counts_private_without_a_subject() -> None:
    """Legacy calls without an owner return zero counts even with active connections."""
    service = WearablesCompatibilityService()
    user = "device-owner"
    service.apple_register_device(user, {"device_id": "aw1"})
    service.apple_start_session(user, "aw1", "meditation")
    service.wearable_connect_simulated(user, "garmin")
    service.wearable_connect_simulated(user, "whoop")
    service.terra_connect_simulated(user, "OURA")
    for status, fields in (
        (service.apple_status, ("registered_devices", "active_sessions")),
        (service.wearable_status, ("garmin_connections", "whoop_connections")),
        (service.terra_status, ("connected_users",)),
    ):
        for field in fields:
            assert status(user)[field] == 1
            assert status("separate")[field] == 0
            assert status()[field] == 0
