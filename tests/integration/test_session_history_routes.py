# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history route tests
"""Real API proof for restart, concurrency, BOLA, replay and offline recovery."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from fluctara.api.v1.delivery import reset_delivery_store
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.programme_catalogue import (
    EvidenceCeiling,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
)
from fluctara.contracts.qualification import (
    QualificationClaim,
    QualificationClaimCreate,
    QualificationStatus,
    QualificationTransitionRequest,
)
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import SessionHistoryAnnotationRecord, SessionHistoryRecord
from fluctara.devices.capability import CapabilityDiscoveryService
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.profiles.policy import PROFILE_SCHEMA_VERSION
from fluctara.programmes.store import ProgrammeStore
from fluctara.qualification.registry import QualificationRegistry
from fluctara.server import _AUTH_SECRET, create_app
from tests.paid_membership import join_plan, own_billing
from tests.qualification_support import current_evidence

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")
OWNER = "history-owner"
API = "/api/v1/session-history"


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load the production protocol-package contract fixture."""

    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture
def history_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    examples: dict[str, Any],
) -> Iterator[tuple[Any, Path, Path, datetime]]:
    """Start isolated primary and delivery stores with exact runtime authorities."""

    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    database = tmp_path / "history.db"
    delivery = tmp_path / "delivery.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_DELIVERY_DB_PATH", str(delivery))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "history-route-encryption-key")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", OWNER)
    reset_delivery_store()
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    compile_at = datetime.now(UTC).replace(microsecond=0)
    capability_payload = deepcopy(examples["capability"])
    capability_payload["channels"][0]["calibration"] = {
        "state": "current",
        "calibration_id": "cal-audio-1",
        "observed_at_ns": 1,
        "expires_at_ns": 9_000_000_000_000_000,
        "authority": "device_reported",
        "source_ref": "history-integration-calibration",
    }
    qualification_fixture = QualificationClaim.model_validate(examples["qualification"])
    session = engine_mod.get_session()
    try:
        programmes = ProgrammeStore(session)
        programmes.create_programme(
            OWNER,
            OWNER,
            ProgrammeCreate(
                idempotency_key="history-programme-create",
                programme_id="programme.focus",
                slug="history-focus",
                title="History Focus",
            ),
        )
        programmes.create_version(
            OWNER,
            OWNER,
            "programme.focus",
            ProgrammeVersionCreate(
                idempotency_key="history-programme-version",
                expected_revision=1,
                version="1.0.0",
                name="History Focus One",
                description="A bounded local technical programme.",
                locales=("en-US",),
                compatibility=(f"package-sha256:{examples['package_v1']['package_sha256']}",),
                evidence_ceiling=EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC,
            ),
        )
        programmes.transition_version(
            OWNER,
            OWNER,
            "programme.focus",
            "1.0.0",
            ProgrammeVersionTransition(
                idempotency_key="history-programme-active",
                expected_revision=2,
                target=ProgrammeLifecycle.ACTIVE,
                reason="activate exact history fixture",
            ),
        )
        CapabilityDiscoveryService(session).record_descriptor(
            OWNER,
            CapabilityDescriptor.model_validate(capability_payload),
        )
        qualifications = QualificationRegistry(session)
        draft = qualifications.create_claim(
            OWNER,
            OWNER,
            QualificationClaimCreate(
                qualification_id="qualification.audio.1",
                target=qualification_fixture.target,
                evidence=current_evidence(qualification_fixture, compile_at),
                limitations=(),
                expires_at=compile_at + timedelta(days=30),
            ),
        )
        review = qualifications.transition(
            OWNER,
            OWNER,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=1,
                target_status=QualificationStatus.UNDER_REVIEW,
                reason_code="history.review",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
        qualifications.transition(
            OWNER,
            OWNER,
            draft.qualification_id,
            QualificationTransitionRequest(
                expected_version=review.version,
                target_status=QualificationStatus.QUALIFIED,
                reason_code="history.qualified",
                evidence_ids=("evidence.audio.positive",),
            ),
        )
    finally:
        session.close()
    try:
        yield create_app(), database, delivery, compile_at
    finally:
        reset_delivery_store()
        reset_rights_store()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any, owner_id: str = OWNER) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner_id, _AUTH_SECRET)}"
    return client


def _grant(client: TestClient, purpose: str) -> None:
    response = client.post("/api/v1/privacy/consent", json={"purpose": purpose, "granted": True})
    assert response.status_code == 200, response.text


def _seed_owner(client: TestClient, examples: dict[str, Any], observed: datetime) -> None:
    _grant(client, "PUR-PERSONALISE")
    _grant(client, "PUR-DEVICE")
    candidate = {
        "candidate_id": "candidate.audio",
        "programme_id": "programme.focus",
        "programme_version": "1.0.0",
        "qualification_id": "qualification.audio.1",
        "package": examples["package_v1"],
        "adaptation_preferences": [
            {
                "adaptation_id": "audio.pressure.target",
                "conservative_value": 0.01,
                "standard_value": 0.03,
            }
        ],
    }
    registration = client.post(
        "/api/v1/personalization/constraint-candidates",
        json={
            "idempotency_key": "history-candidate-registration",
            "display_name": "Calibrated audio",
            "candidate": candidate,
        },
    )
    assert registration.status_code == 201, registration.text
    profile = client.post(
        "/api/v1/body-profile/revisions",
        json={
            "idempotency_key": "history-profile-1",
            "expected_revision": 0,
            "schema_version": PROFILE_SCHEMA_VERSION,
            "notice_version": notice_version_for("PUR-PERSONALISE"),
            "purpose_id": "PUR-PERSONALISE",
            "fields": [
                {
                    "field_id": "FLD-PREF-INTENSITY",
                    "state": "value",
                    "value": "conservative",
                    "provenance": "self_report",
                    "confidence": "declared",
                    "effective_at": observed.isoformat(),
                    "expires_at": (observed + timedelta(hours=12)).isoformat(),
                }
            ],
        },
    )
    assert profile.status_code == 201, profile.text

    def field(field_id: str, value: str) -> dict[str, Any]:
        result: dict[str, Any] = {
            "field_id": field_id,
            "state": "value",
            "value": value,
            "observed_at": observed.isoformat(),
            "expires_at": (observed + timedelta(minutes=30)).isoformat(),
            "uncertainty": 0.1,
        }
        if field_id == "CTX-SENSOR-QUALITY":
            result.update(
                {
                    "source": "device_import",
                    "quality": "measured_with_quality",
                    "method": "history-frame-quality",
                    "frame_id": "history-frame-1",
                }
            )
        else:
            result.update({"source": "self_report", "quality": "declared"})
        return result

    context = client.post(
        "/api/v1/context-profile/events",
        json={
            "idempotency_key": "history-context-1",
            "expected_revision": 0,
            "schema_version": "fluctara.context-profile.v1",
            "notice_version": PURPOSE_REGISTRY_VERSION,
            "fields": [
                field("CTX-ACTIVITY", "resting"),
                field("CTX-SELF-REPORT", "ready"),
                field("CTX-SENSOR-QUALITY", "good"),
            ],
        },
    )
    assert context.status_code == 201, context.text


def _command(compile_at: datetime) -> dict[str, Any]:
    return {
        "programme_id": "programme.focus",
        "programme_version": "1.0.0",
        "expected_profile_revision": 1,
        "context_revision": 1,
        "device_id": "device.audio.1",
        "compile_at": compile_at.isoformat(),
        "user_stop_active": False,
        "contraindication_refs": [],
        "candidate_ids": ["candidate.audio"],
    }


def _compiled_event(channel_id: str, identity: str, observed: datetime) -> dict[str, Any]:
    return {
        "event_id": f"compiled-{identity}-{channel_id}",
        "idempotency_key": f"compiled-{identity}-{channel_id}",
        "channel_id": channel_id,
        "device_ref": "device.audio.1",
        "checkpoint": "compiled",
        "availability": "declared",
        "observation_layer": "compiler",
        "observed_at": {
            "schema": "fluctara.scientific-time.v1",
            "role": "utc_wall",
            "origin": "wall_clock_observed",
            "domain_id": "browser.wall-clock.ms",
            "epoch_id": "unix",
            "ticks": int(observed.timestamp() * 1000),
            "sequence": None,
            "uncertainty_ns": 1_000_000,
        },
        "clock_alignment": {
            "state": "unaligned",
            "correction_ref": None,
            "residual_uncertainty_ns": 1_000_000,
        },
        "reason_code": None,
        "delivery_fraction": None,
        "metadata": {"source": "session-history-integration"},
    }


def _create_history(client: TestClient, compile_at: datetime, identity: str) -> dict[str, Any]:
    command = _command(compile_at)
    compiled = client.post(
        "/api/v1/personalization/constraint-compile/registered",
        json=command,
    )
    assert compiled.status_code == 200, compiled.text
    result = compiled.json()
    receipt = client.post(
        "/api/v1/delivery/receipts",
        json={
            "idempotency_key": f"history-receipt-{identity}",
            "ir_id": result["compilation"]["ir"]["ir_id"],
            "ir_digest": f"sha256:{result['compilation']['ir_sha256']}",
            "expected_channel_ids": [
                channel["channel_id"] for channel in result["compilation"]["ir"]["channels"]
            ],
        },
    )
    assert receipt.status_code == 201, receipt.text
    receipt_value = receipt.json()
    for channel_id in receipt_value["expected_channel_ids"]:
        appended = client.post(
            f"/api/v1/delivery/receipts/{receipt_value['receipt_id']}/events",
            json=_compiled_event(channel_id, identity, compile_at),
        )
        assert appended.status_code == 200, appended.text
    history = client.post(
        API,
        json={
            "idempotency_key": f"history-record-{identity}",
            "receipt_id": receipt_value["receipt_id"],
            "command": command,
            "expected_constraint_sha256": result["constraint_sha256"],
            "expected_ir_sha256": result["compilation"]["ir_sha256"],
        },
    )
    assert history.status_code == 201, history.text
    return cast(dict[str, Any], history.json())


def test_history_is_persisted_paginated_reconstructable_and_owner_scoped(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
) -> None:
    """Original records survive restart and expose no foreign-ID oracle."""

    app, database, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    first = _create_history(owner, compile_at, "one")
    second = _create_history(owner, compile_at + timedelta(seconds=1), "two")
    assert first["data_label"] == "original"
    assert first["replay"] == {"eligible": True, "reasons": []}

    page = owner.get(API, params={"limit": 1})
    assert page.status_code == 200
    assert [item["history_id"] for item in page.json()["items"]] == [second["history_id"]]
    cursor = page.json()["next_cursor"]
    assert cursor
    next_page = owner.get(API, params={"limit": 1, "cursor": cursor})
    assert [item["history_id"] for item in next_page.json()["items"]] == [first["history_id"]]
    tampered = owner.get(API, params={"cursor": f"{cursor}x"})
    assert (tampered.status_code, tampered.json()) == (
        422,
        {"detail": "history cursor is invalid or belongs to another owner"},
    )

    comparison = owner.get(
        f"{API}/compare",
        params={"left": first["history_id"], "right": second["history_id"]},
    )
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["conclusion"] == "comparison_only_no_causal_inference"
    replay = owner.post(f"{API}/{first['history_id']}/replay")
    assert replay.status_code == 200, replay.text
    assert replay.json()["data_label"] == "reconstructed"
    assert replay.json()["execution_started"] is False
    assert replay.json()["result"]["constraint_sha256"] == first["constraint_sha256"]

    stranger = _client(app, "history-stranger")
    stranger_listing = stranger.get(API)
    assert stranger_listing.status_code == 200
    page = stranger_listing.json()
    assert (page["items"], page["next_cursor"], page["older_entries"]) == ([], None, 0)
    stranger_export = stranger.get(f"{API}/export")
    assert stranger_export.status_code == 200, stranger_export.text
    assert (
        stranger_export.json()["entries"],
        stranger_export.json()["tombstones"],
    ) == ([], [])
    for foreign in (
        stranger.get(f"{API}/{first['history_id']}"),
        stranger.post(f"{API}/{first['history_id']}/replay"),
    ):
        assert (foreign.status_code, foreign.json()) == (
            404,
            {"detail": "session history not found"},
        )
    foreign_cursor = stranger.get(API, params={"cursor": cursor})
    assert (foreign_cursor.status_code, foreign_cursor.json()) == (
        422,
        {"detail": "history cursor is invalid or belongs to another owner"},
    )

    reset_delivery_store()
    reset_rights_store()
    engine_mod.init_db(sqlite_url_for_path(database))
    restarted = _client(create_app())
    after_restart = restarted.get(f"{API}/{first['history_id']}")
    assert after_restart.status_code == 200, after_restart.text
    assert after_restart.json()["constraint_sha256"] == first["constraint_sha256"]


def test_the_plan_shows_a_window_and_keeps_the_older_entries(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
    tmp_path: Path,
) -> None:
    """Free shows seven days, Premium ninety; the export and the single entry have all."""
    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    entries = [
        _create_history(owner, compile_at + timedelta(seconds=n), f"window-{n}")["history_id"]
        for n in range(3)
    ]
    with engine_mod.get_session() as db:
        for history_id, days in zip(entries, (100, 30, 1), strict=True):
            db.execute(
                update(SessionHistoryRecord)
                .where(SessionHistoryRecord.history_id == history_id)
                .values(created_at=datetime.now(UTC) - timedelta(days=days))
            )
        db.commit()

    def shown() -> tuple[list[str], int, bool]:
        page = owner.get(API).json()
        names = [item["history_id"] for item in page["items"]]
        return names, page["older_entries"], page["shown_since"] is None

    with own_billing(tmp_path):
        assert shown() == (entries[2:], 2, False)
        absent = {
            "operation_id": "offline-delete-absent",
            "history_id": "history-absent",
            "action": "delete_history",
            "expected_revision": 1,
        }
        sync = owner.post(f"{API}/sync", json={"device_id": "phone", "operations": [absent]})
        assert sync.json()["acknowledgements"][0]["status"] == "not_found"
        assert sync.json()["page"]["older_entries"] == 2
        join_plan(OWNER, "PREMIUM")
        assert shown() == ([entries[2], entries[1]], 1, False)
        exported = owner.get(f"{API}/export").json()["entries"]
        assert {item["history_id"] for item in exported} == set(entries)
        assert owner.get(f"{API}/{entries[0]}").status_code == 200
        join_plan(OWNER, "PRO")
        assert shown() == (entries[::-1], 0, True)


def test_annotations_corrections_concurrency_sync_and_deletion_recover_cleanly(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
) -> None:
    """Append-only notes resolve races and delete content without deleting evidence."""

    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history = _create_history(owner, compile_at, "annotations")
    history_id = history["history_id"]
    outcome = {
        "idempotency_key": "history-outcome-1",
        "kind": "outcome",
        "summary": "Self-reported comfort after playback.",
        "observed_at": compile_at.isoformat(),
        "outcome_value": 4,
        "outcome_unit": "five_point_scale",
    }
    added = owner.post(
        f"{API}/{history_id}/annotations",
        params={"expected_revision": 1},
        json=outcome,
    )
    assert added.status_code == 200, added.text
    annotation_id = added.json()["annotations"][0]["annotation_id"]
    corrected = owner.post(
        f"{API}/{history_id}/annotations",
        params={"expected_revision": 2},
        json={
            **outcome,
            "idempotency_key": "history-outcome-correction",
            "summary": "Corrected self-report: neutral comfort.",
            "outcome_value": 3,
            "correction_of": annotation_id,
        },
    )
    assert corrected.status_code == 200, corrected.text
    assert len(corrected.json()["annotations"]) == 1
    assert len(corrected.json()["annotation_history"]) == 2
    assert corrected.json()["annotation_history"][0]["corrected_by"] is not None

    def race(identity: str) -> int:
        client = _client(app)
        response = client.post(
            f"{API}/{history_id}/annotations",
            params={"expected_revision": 3},
            json={
                "idempotency_key": f"history-race-{identity}",
                "kind": "note",
                "summary": f"Concurrent note {identity}",
                "observed_at": compile_at.isoformat(),
            },
        )
        return int(response.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(race, ("a", "b")))
    assert statuses == [200, 409]
    current = owner.get(f"{API}/{history_id}").json()

    sync_request = {
        "device_id": "offline-browser-one",
        "operations": [
            {
                "operation_id": "offline-note-one",
                "history_id": history_id,
                "action": "add_annotation",
                "expected_revision": current["revision"],
                "annotation": {
                    "idempotency_key": "offline-note-content-one",
                    "kind": "adverse",
                    "summary": "User stopped after discomfort.",
                    "severity": "moderate",
                    "observed_at": compile_at.isoformat(),
                },
            }
        ],
    }
    synced = owner.post(f"{API}/sync", json=sync_request)
    assert synced.status_code == 200, synced.text
    assert synced.json()["acknowledgements"][0]["status"] == "applied"
    replayed = owner.post(f"{API}/sync", json=sync_request)
    assert replayed.status_code == 200, replayed.text
    assert replayed.json()["acknowledgements"][0]["status"] == "replayed"

    latest = owner.get(f"{API}/{history_id}").json()
    deleted = owner.request(
        "DELETE",
        f"{API}/{history_id}",
        json={
            "idempotency_key": "history-delete-one",
            "expected_revision": latest["revision"],
        },
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted_annotations"] == 4
    for gone in (owner.get(f"{API}/{history_id}"), owner.post(f"{API}/{history_id}/replay")):
        assert (gone.status_code, gone.json()) == (404, {"detail": "session history not found"})
    export = owner.get(f"{API}/export")
    assert export.status_code == 200, export.text
    assert export.json()["entries"] == []
    assert export.json()["tombstones"][0]["history_id"] == history_id
    session = engine_mod.get_session()
    try:
        residual_annotations = tuple(
            session.scalars(
                select(SessionHistoryAnnotationRecord).where(
                    SessionHistoryAnnotationRecord.history_id == history_id
                )
            )
        )
    finally:
        session.close()
    assert residual_annotations == ()
    repeated = owner.request(
        "DELETE",
        f"{API}/{history_id}",
        json={
            "idempotency_key": "history-delete-one",
            "expected_revision": latest["revision"],
        },
    )
    assert repeated.json() == deleted.json()


def test_replay_refuses_withdrawn_programme_and_reports_current_reason(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
) -> None:
    """A retained original remains visible when current programme safety is withdrawn."""

    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history = _create_history(owner, compile_at, "withdrawn")
    session = engine_mod.get_session()
    try:
        ProgrammeStore(session).transition_version(
            OWNER,
            OWNER,
            "programme.focus",
            "1.0.0",
            ProgrammeVersionTransition(
                idempotency_key="history-programme-withdrawn",
                expected_revision=3,
                target=ProgrammeLifecycle.WITHDRAWN,
                reason="withdraw exact setup before reconstruction",
            ),
        )
    finally:
        session.close()
    replay = owner.post(f"{API}/{history['history_id']}/replay")
    assert replay.status_code == 422, replay.text
    retained = owner.get(f"{API}/{history['history_id']}")
    assert retained.status_code == 200
    assert retained.json()["replay"]["eligible"] is False
    assert retained.json()["data_label"] == "original"


def test_original_render_reference_uses_history_owner_and_original_ir(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
) -> None:
    """An original compile pointer is metadata only and remains owner scoped."""
    app, _, _, compile_at = history_runtime
    with _client(app) as owner:
        _seed_owner(owner, examples, compile_at)
        entry = _create_history(owner, compile_at, "workspace-reference")
        path = f"/api/v1/workspace-references/session-history/{entry['history_id']}"
        response = owner.get(path, params={"version": "1"})
        assert response.status_code == 200, response.text
        inspection = response.json()
        assert inspection["artifact"] == "compiled_ir"
        assert inspection["execution_authorised"] is False
        assert inspection["reference"]["sha256"] == entry["ir_sha256"]
        assert inspection["duration_ns"].isdecimal()
        assert (
            owner.post("/api/v1/workspace-references/resolve", json=inspection["reference"]).json()
            == inspection
        )
        assert owner.get(path, params={"version": "2"}).status_code == 422
        with _client(app, "other-owner") as other:
            assert other.get(path, params={"version": "1"}).status_code == 404
            assert (
                other.post(
                    "/api/v1/workspace-references/resolve", json=inspection["reference"]
                ).status_code
                == 404
            )


def test_annotation_without_the_server_key_is_a_fixed_503(
    history_runtime: tuple[Any, Path, Path, datetime],
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unset encryption key is server setup: the caller reads a fixed sentence."""

    app, _, _, compile_at = history_runtime
    owner = _client(app)
    _seed_owner(owner, examples, compile_at)
    history = _create_history(owner, compile_at, "key-gone")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    route_logger = logging.getLogger("fluctara.api.v1.session_history")
    monkeypatch.setattr(route_logger, "handlers", [*route_logger.handlers, caplog.handler])
    caplog.set_level(logging.WARNING, logger="fluctara.api.v1.session_history")
    refused = owner.post(
        f"{API}/{history['history_id']}/annotations",
        params={"expected_revision": 1},
        json={
            "idempotency_key": "history-outcome-without-key",
            "kind": "outcome",
            "summary": "Self-reported comfort after playback.",
            "observed_at": compile_at.isoformat(),
            "outcome_value": 4,
            "outcome_unit": "five_point_scale",
        },
    )
    assert (refused.status_code, refused.json()) == (
        503,
        {"detail": "Session history is temporarily unavailable. Please try again later."},
    )
    assert "session history encryption key is required" in caplog.text
