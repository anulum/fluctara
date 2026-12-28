# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pending consent read inventory
"""Keep named read decisions aligned with authenticated store operations."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1.privacy import get_rights_store
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.biometric_retention import BIOMETRIC_FORGETTERS
from fluctara.privacy.cleanup_reads import READS, socket_purposes
from fluctara.privacy.cleanup_recovery import cleanup_worker, retry_pending_cleanups
from tests.cleanup_inventory import INDEPENDENT_MODULES, OTHER_OPERATIONS
from tests.integration.test_biometric_route_inventory import ROUTES

# Endpoints for each store are declared in READS under these modules.
# An erasure adapter cannot be added without identifying its readers.
_READERS = {
    "personalization.calibration_passport:forget_measured_anchors": "calibration_passport",
    "platform.profile_io_store:forget_biometric_baseline": "profileio profilesexport",
    "protocols.breath_pacer_compat:forget_heart_derived_resonance": "breathpacer",
    "fnirs.suite:forget_fnirs_readings": "fnirs",
    "api.v1.intelligence:forget_biometric_state": "intelligence",
    "intelligence.continuous_monitor_compat:forget_monitor_readings": "monitorcompat",
    "devices.wearables_compat:forget_wearable_readings": (
        "wearablescompat.apple_watch wearablescompat.terra "
    ),
    "api.v1.ans:forget_ans_sessions": "ans",
    "intelligence.arsis_closedloop_compat:forget_arsis_closed_loop": "arsisclosedloop",
    "closedloop.compat:forget_closed_loop": "closedloopcompat",
    "safety.flight_recorder:forget_safety_flight_records": "closedloop",
    "privacy.retired_multiperson:forget_multiperson_biometrics": "retired",
    "sessions.group:forget_group_evs": "groupsessions",
    "api.v1.aicompat:forget_tuning_biometrics": "aicompat",
    "api.v1.aicontentcompat:forget_script_biometrics": "aicontentcompat",
    "api.v1.xrcompat:forget_eye_tracking": "xrcompat",
    "intelligence.adaptive_session_compat:forget_adaptive_sessions": "adaptivecompat",
    "api.v1.effectiveness_compat:forget_effectiveness": "effectiveness",
    "api.v1.vibranaentrainmentcompat:forget_entrainment_biometrics": "vibranaentrainmentcompat",
    "api.v1.multiprotocolentrainmentcompat:forget_session_biofeedback": (
        "multiprotocolentrainmentcompat "
    ),
    "api.v1.advancedaicompat.state:forget_outcome_biometrics": "advancedaicompat.routes",
    "analytics.orm_session_analytics:forget_session_biometrics": (
        "analytics analyticscharts progress "
    ),
    "api.v1.analyticscompat.state:forget_session_biometrics": (
        "analyticscompat.routes analyticscompat.aliases "
    ),
    "datacollection.orm_store:forget_outcome_biometrics": "datacollection",
    "api.v1.sessions:forget_session_recordings": "sessions predictor",
    "api.v1.chakraassessmentsession:forget_biofeedback_logs": "chakraassessmentsession",
    "protocols.breath_pacer_compat:forget_session_hrv": "breathpacer",
    "ws.breath_pacer:forget_socket_readings": "/ws/breath-pacer/example",
    "ws.compat:forget_compat_readings": "/ws/biometrics /ws/adaptation",
    "api.v1.clinical:forget_outcome_readings": "clinical",
    "api.v1.biometrics:forget_biometric_buffers": "biometrics",
    "api.v1.devices:forget_device_biometrics": "devices devicescompat",
    "ws.devices:forget_ws_device_biometrics": "/ws/devices",
    "api.v1.evs:forget_evs_readings": "evs",
    "closedloop.provider:forget_coordinator": "closedloop",
    "sessions.registry:forget_orchestrator": "orchestrator",
    "personalization.orm_questionnaire:forget_questionnaire_responses": "personalization",
    "health_data.report_retention:forget_tracker_reports": "health_data",
    "therapy.report_retention:forget_therapy_reports": "therapy therapycompat health_data",
    "experiments.health_records:forget_study_health_records": "experiment_studio",
    "privacy.wellness_reports:forget_wellness_reports": "wellnessai wellnessaicompat.routes",
    "privacy.score_retention:forget_scores": (
        "coachcompat.v3_routes thetagamma discovery braincoach personalization "
        "protocolgen adaptiveprotocolcompat "
    ),
    "voiceai.suite:forget_voice_biomarkers": "voiceai",
    "voiceai.twin_retention:forget_voice_twins": "voiceai aivoicecompat",
    "ws.evs:forget_socket_scorers": "/ws/evs",
    "api.v1.scpn:forget_compiled_bridge": "scpn scpncompat",
    "api.v1.notifications:forget_biometric_notifications": "notifications notificationscompat",
    "ws.notifications:forget_socket_biometric_notifications": "/ws/notifications",
    "api.v1.aigencompat:forget_outcome_biometric_metrics": "aigencompat",
    "coherencehealing.persistence:forget_coherence_healing_biometrics": "lazarus",
    "api.v1.sleep:forget_tmr_gate_sessions": "sleep",
    "sleep.journal_retention:forget_sleep_journal": "sleep",
    "clinical.orm_scip_compat_store:forget_scip_session_readings": "scipcompat",
}


def test_every_erasure_store_has_a_read_decision() -> None:
    """Check both directions of the map, including socket-only adapters."""
    assert {"fluctara." + entry for entry in _READERS} == set(BIOMETRIC_FORGETTERS)
    covered = set()
    for entry, readers in _READERS.items():
        if readers == "retired":
            assert entry == "privacy.retired_multiperson:forget_multiperson_biometrics"
            continue
        for name in readers.split():
            if name.startswith("/"):
                assert "PUR-BIOMETRIC" in socket_purposes(name)
            else:
                covered.add(name)
    assert covered == {
        module
        for (module, _), purposes in READS.items()
        if "PUR-BIOMETRIC" in purposes and not module.startswith("privacy")
    }


def test_registered_reads_have_a_decision() -> None:
    """Review every registered operation, including writes that return prior readings."""
    assert not socket_purposes("/ws/chat")
    independent = {(k, v) for k, names in OTHER_OPERATIONS.items() for v in names.split()}
    registered = set()
    for route in ROUTES.values():
        key = (route.endpoint.__module__.removeprefix("fluctara.api.v1."), route.endpoint.__name__)
        registered.add(key)
        assert sum((key in READS, key in independent, key[0] in INDEPENDENT_MODULES)) == 1, key
    assert (independent | READS.keys()) <= registered
    assert {module for module, _ in registered} >= INDEPENDENT_MODULES


def test_pending_devices_and_unreadable_journal(
    client: TestClient, grant_biometrics: Callable[[str], None], tmp_path: Path
) -> None:
    """Device disconnection holds only affected reads. A failed journal denies exports."""
    user = "pending-device"
    grant_biometrics(user)
    token = create_token(user, get_auth_secret())
    client.headers["Authorization"] = "Bearer " + token
    store = get_rights_store()
    store.repeat_cleanup(user, "PUR-DEVICE")
    assert client.get("/api/v1/devices/data").status_code == 503
    assert client.get("/api/v1/sessions").is_success
    with (
        pytest.raises(WebSocketDisconnect) as disconnected,
        client.websocket_connect("/ws/devices?token=" + token),
    ):
        pytest.fail("a pending device was connected")
    assert disconnected.value.code == 1013
    store.finish_cleanup(user, "PUR-DEVICE")
    assert client.get("/api/v1/devices/data").is_success
    store.repeat_cleanup(user, "PUR-BIOMETRIC")
    assert client.get("/api/v1/lazarus/session").status_code == 503
    assert client.get("/api/v1/progress/summary").status_code == 503
    assert (
        client.post(
            "/api/v1/theta-gamma/session/state",
            json={"session_id": "example", "elapsed_seconds": 0},
        ).status_code
        == 503
    )
    jobs = "/api/v1/privacy/rights/jobs"
    job = client.post(jobs, json={"operation": "portability", "idempotency_key": "pending-test"})
    assert job.is_success
    assert client.post(f"{jobs}/{job.json()['job_id']}/run").status_code == 503
    with closing(sqlite3.connect(tmp_path / "rights.db")) as db:
        db.execute("DROP TABLE rights_pending_cleanup")
    retry_pending_cleanups()
    for path in ("sessions", "genus/results", "privacy/export"):
        assert client.get("/api/v1/" + path).status_code == 503
    assert client.get("/api/v1/health-data/types").is_success


def test_worker_retries_one_failed_acknowledgement(
    client: TestClient, grant_biometrics: Callable[[str], None], tmp_path: Path
) -> None:
    """The next account drains at startup even when the first cannot be acknowledged."""
    grant_biometrics("first")
    store = get_rights_store()
    purpose = "PUR-DEVICE"
    store.repeat_cleanup("first", purpose)
    store.repeat_cleanup("second", purpose)

    async def recover() -> None:
        """Observe a real timer tick and cleanly join the recovery worker."""
        with closing(sqlite3.connect(tmp_path / "rights.db")) as db:
            db.execute(
                "CREATE TRIGGER hold_first BEFORE DELETE ON rights_pending_cleanup "
                "WHEN OLD.subject_id='first' BEGIN SELECT RAISE(ABORT,'busy'); END"
            )
            async with cleanup_worker():
                assert store.pending_cleanups() == [("first", purpose)]
                db.execute("DROP TRIGGER hold_first")
                async with asyncio.timeout(120):
                    while store.pending_cleanups():
                        await asyncio.sleep(0.25)

    asyncio.run(recover())
    assert store.pending_cleanups() == []
