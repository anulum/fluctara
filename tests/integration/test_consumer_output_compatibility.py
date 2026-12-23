# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consumer Output Compatibility Integration Tests
"""Runtime adaptation, adversarial routes, BOLA, and feedback lifecycle tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.consumer_output import (
    ConsumerOutputFeedbackCorrection,
    ConsumerOutputFeedbackInput,
    ConsumerOutputObservation,
)
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.devices.compatibility_feedback import (
    ConsumerOutputCompatibilityService,
    ConsumerOutputConflictError,
    ConsumerOutputNotFoundError,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

API = "/api/v1/capabilities/consumer-output"
FINGERPRINT = "a" * 64

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "consumer-output-test-key")
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _as(user_id: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _observation(**changes: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "observation_id": "obs.route.1",
        "route_fingerprint": FINGERPRINT,
        "build_id": "web.c10cae2.b98a8e7",
        "observed_at_ms": 1_786_600_000_000,
        "route_state": "active",
        "permission": "granted",
        "route_kind": "browser",
        "route_kind_authority": "platform_reported",
        "sample_rate_hz": 48_000,
        "max_channel_count": 2,
        "output_latency_s": 0.04,
        "platform_family": "linux",
        "browser_family": "chromium",
    }
    result.update(changes)
    return result


def _feedback(profile: dict[str, Any], **changes: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "schema_version": "fluctara.consumer-output-feedback.v1",
        "idempotency_key": "feedback.create.1",
        "profile_id": profile["profile_id"],
        "profile_revision": profile["revision"],
        "build_id": profile["observation"]["build_id"],
        "tested_at_ms": 1_786_600_001_000,
        "outcome": "adverse",
        "stage": "playback",
        "voluntary_consent": True,
        "summary": "Audible crackle at route change; stopped playback.",
    }
    result.update(changes)
    return result


def test_observation_adapts_without_a_device_model_allowlist() -> None:
    """Valid consumer route observations adapt without needing a device allowlist."""
    alice = _as("alice-output")
    response = alice.post(f"{API}/profiles", json=_observation())
    assert response.status_code == 200
    profile = response.json()
    assert profile["adaptation_state"] == "adapted"
    assert profile["render_sample_rate_hz"] == 48_000
    assert profile["render_bit_depth"] == 24
    assert profile["render_channel_count"] == 2
    assert profile["binaural_eligible"] is True
    assert profile["physical_output_unverified"] is True
    assert profile["user_amplification_uncontrolled"] is True
    assert "manufacturer" not in profile["observation"]
    assert "model" not in profile["observation"]

    maximum = alice.post(
        f"{API}/profiles",
        json=_observation(
            observation_id="obs.maximum.1",
            route_fingerprint="c" * 64,
            sample_rate_hz=192_000,
        ),
    ).json()
    assert maximum["render_sample_rate_hz"] == 192_000
    assert maximum["render_bit_depth"] == 32


@pytest.mark.parametrize(
    ("changes", "state", "allowed", "reason"),
    [
        ({"permission": "denied"}, "conservative", True, "permission.denied"),
        ({"sample_rate_hz": 12_345}, "conservative", True, "sample_rate.unknown_or_unsupported"),
        ({"sample_rate_hz": 999_999}, "conservative", True, "sample_rate.unknown_or_unsupported"),
        ({"max_channel_count": 1}, "conservative", True, "channels.mono"),
        ({"max_channel_count": 4_096}, "conservative", True, "channels.unknown_or_contradictory"),
        ({"output_latency_s": 90}, "conservative", True, "latency.contradictory"),
        ({"route_state": "disconnected"}, "blocked", False, "route.disconnected"),
    ],
)
def test_adversarial_or_unavailable_facts_fail_to_visible_bounded_states(
    changes: dict[str, Any], state: str, allowed: bool, reason: str
) -> None:
    """Adversarial or missing route facts degrade into bounded conservative or blocked states."""
    response = _as("alice-output").post(f"{API}/profiles", json=_observation(**changes))
    assert response.status_code == 200
    profile = response.json()
    assert profile["adaptation_state"] == state
    assert profile["playback_allowed"] is allowed
    assert reason in profile["reason_codes"]
    if state != "adapted":
        assert profile["binaural_eligible"] is False or reason == "latency.contradictory"


def test_route_change_versions_same_profile_and_new_route_gets_new_profile() -> None:
    """Route parameter updates bump profile revision while new fingerprints allocate new IDs."""
    alice = _as("alice-output")
    first = alice.post(f"{API}/profiles", json=_observation()).json()
    changed = alice.post(
        f"{API}/profiles",
        json=_observation(observation_id="obs.route.2", sample_rate_hz=96_000),
    ).json()
    other = alice.post(
        f"{API}/profiles",
        json=_observation(observation_id="obs.other.1", route_fingerprint="b" * 64),
    ).json()
    assert changed["profile_id"] == first["profile_id"]
    assert changed["revision"] == 2
    assert changed["render_sample_rate_hz"] == 96_000
    assert other["profile_id"] != first["profile_id"]
    assert len(alice.get(f"{API}/profiles").json()) == 2


def test_observation_id_replays_exact_result_and_rejects_lying_reuse() -> None:
    """Repeated observation IDs replay identical results and reject mutated inputs."""
    alice = _as("alice-output")
    first = alice.post(f"{API}/profiles", json=_observation()).json()
    alice.post(
        f"{API}/profiles", json=_observation(observation_id="obs.route.2", sample_rate_hz=96_000)
    )
    assert alice.post(f"{API}/profiles", json=_observation()).json() == first
    conflict = alice.post(f"{API}/profiles", json=_observation(sample_rate_hz=192_000))
    assert (conflict.status_code, conflict.json()) == (
        409,
        {"detail": "observation_id was reused with different input"},
    )


def test_a_page_that_stays_open_does_not_grow_the_stored_profile() -> None:
    """Only the newest answers stay for a replay, so a route's record has a bounded size."""
    alice = _as("alice-output")

    def observe(first: int, last: int) -> tuple[list[dict[str, Any]], int]:
        answers = [
            alice.post(f"{API}/profiles", json=_observation(observation_id=f"obs.page.{n:03d}"))
            for n in range(first, last + 1)
        ]
        assert {answer.status_code for answer in answers} == {200}
        with _Session() as db:
            (row,) = db.scalars(select(GenericStore)).all()
            return [answer.json() for answer in answers], len(row.data_json)

    early, size = observe(1, 60)
    assert [profile["revision"] for profile in early] == list(range(1, 61))
    later, grown = observe(61, 160)
    assert abs(grown - size) < size / 100

    replay = alice.post(f"{API}/profiles", json=_observation(observation_id="obs.page.111"))
    assert replay.json() == later[50]
    forgotten = alice.post(f"{API}/profiles", json=_observation(observation_id="obs.page.110"))
    assert (forgotten.status_code, forgotten.json()["revision"]) == (200, 161)
    assert alice.get(f"{API}/profiles").json() == [forgotten.json()]


def test_feedback_is_voluntary_revisioned_encrypted_and_deletable() -> None:
    """Consumer output feedback supports encrypted storage, revisioned corrections, and erasure."""
    alice = _as("alice-output")
    profile = alice.post(f"{API}/profiles", json=_observation()).json()
    request = _feedback(profile)
    created = alice.post(f"{API}/feedback", json=request)
    assert created.status_code == 200
    feedback = created.json()
    assert feedback["revisions"][0]["feedback"]["outcome"] == "adverse"
    assert alice.post(f"{API}/feedback", json=request).json() == feedback

    with _Session() as db:
        rows = (
            db.query(GenericStore)
            .filter(GenericStore.engine == "consumer_output_compatibility")
            .all()
        )
        assert rows
        assert all(row.data_json.startswith("phi1:") for row in rows)
        assert all("Audible crackle" not in row.data_json for row in rows)

    replacement = deepcopy(request)
    replacement.update(
        idempotency_key="feedback.replacement.2",
        outcome="degraded",
        summary="Correction: brief crackle, playback remained usable.",
    )
    correction = {
        "idempotency_key": "feedback.correct.2",
        "expected_revision": 1,
        "replacement": replacement,
    }
    corrected = alice.post(f"{API}/feedback/{feedback['feedback_id']}/corrections", json=correction)
    assert corrected.status_code == 200
    corrected_body = corrected.json()
    assert corrected_body["current_revision"] == 2
    assert [item["feedback"]["outcome"] for item in corrected_body["revisions"]] == [
        "adverse",
        "degraded",
    ]
    assert (
        alice.post(f"{API}/feedback/{feedback['feedback_id']}/corrections", json=correction).json()
        == corrected_body
    )
    conflicting_correction = deepcopy(correction)
    conflicting_correction["replacement"] = {
        **replacement,
        "summary": "Conflicting replay",
    }
    assert (
        alice.post(
            f"{API}/feedback/{feedback['feedback_id']}/corrections",
            json=conflicting_correction,
        ).status_code
        == 409
    )

    deletion_request = {"idempotency_key": "feedback.delete.2", "expected_revision": 2}
    deleted = alice.request(
        "DELETE", f"{API}/feedback/{feedback['feedback_id']}", json=deletion_request
    )
    assert deleted.status_code == 200
    deletion = deleted.json()
    assert deletion["deleted"] is True
    assert (
        alice.request(
            "DELETE", f"{API}/feedback/{feedback['feedback_id']}", json=deletion_request
        ).json()
        == deletion
    )
    assert alice.get(f"{API}/feedback/{feedback['feedback_id']}").status_code == 404
    assert alice.get(f"{API}/feedback").json() == []

    with _Session() as db:
        row = (
            db.query(GenericStore)
            .filter(
                GenericStore.engine == "consumer_output_compatibility",
                GenericStore.entity_type == "feedback",
            )
            .one()
        )
        assert "Audible crackle" not in row.data_json
        assert "brief crackle" not in row.data_json


def test_feedback_rejects_missing_consent_stale_profile_and_cross_owner_access() -> None:
    """Feedback creation enforces consent, current profile revision, and owner isolation."""
    alice = _as("alice-output")
    bob = _as("bob-output")
    profile = alice.post(f"{API}/profiles", json=_observation()).json()
    missing_consent = _feedback(profile)
    missing_consent.pop("voluntary_consent")
    assert alice.post(f"{API}/feedback", json=missing_consent).status_code == 422
    stale = _feedback(profile, profile_revision=2)
    refused = alice.post(f"{API}/feedback", json=stale)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "profile revision 2 is stale; current revision is 1"},
    )
    created = alice.post(f"{API}/feedback", json=_feedback(profile)).json()
    feedback_id = created["feedback_id"]
    profile_id = profile["profile_id"]
    foreign_profile = bob.get(f"{API}/profiles/{profile_id}")
    foreign_feedback = bob.get(f"{API}/feedback/{feedback_id}")
    assert (foreign_profile.status_code, foreign_profile.json()) == (
        404,
        {"detail": "consumer output profile not found"},
    )
    assert (foreign_feedback.status_code, foreign_feedback.json()) == (
        404,
        {"detail": "consumer output feedback not found"},
    )
    assert bob.get(f"{API}/profiles").json() == []
    assert bob.get(f"{API}/feedback").json() == []


def test_unknown_route_and_invalid_numbers_do_not_become_supported_facts() -> None:
    """Unknown route metadata fails conservative and non-numeric fields fail validation."""
    alice = _as("alice-output")
    unknown = alice.post(
        f"{API}/profiles",
        json=_observation(
            route_state="unknown",
            permission="unavailable",
            sample_rate_hz=None,
            max_channel_count=None,
            output_latency_s=None,
        ),
    )
    assert unknown.status_code == 200
    body = unknown.json()
    assert body["adaptation_state"] == "conservative"
    assert "route.unconfirmed" in body["reason_codes"]
    assert "permission.unavailable" in body["reason_codes"]
    assert "channels.unknown_or_contradictory" in body["reason_codes"]
    assert alice.post(f"{API}/profiles", json=_observation(sample_rate_hz="NaN")).status_code == 422


def test_feedback_conflicts_are_fail_closed_and_negative_reports_remain_listed() -> None:
    """Conflicting feedback creates and corrections fail closed without hiding adverse entries."""
    alice = _as("alice-output")
    profile = alice.post(f"{API}/profiles", json=_observation()).json()
    request = _feedback(profile)
    created = alice.post(f"{API}/feedback", json=request).json()
    feedback_id = created["feedback_id"]

    conflicting_create = _feedback(profile, summary="Different bytes")
    reused = alice.post(f"{API}/feedback", json=conflicting_create)
    assert (reused.status_code, reused.json()) == (
        409,
        {"detail": "idempotency key was reused with different input"},
    )
    wrong_build = _feedback(profile, idempotency_key="feedback.wrong-build", build_id="web.other")
    mismatched = alice.post(f"{API}/feedback", json=wrong_build)
    assert (mismatched.status_code, mismatched.json()) == (
        409,
        {"detail": "feedback build does not match the linked profile"},
    )
    assert (
        alice.get(f"{API}/feedback").json()[0]["revisions"][0]["feedback"]["outcome"] == "adverse"
    )

    missing_correction = {
        "idempotency_key": "feedback.correct.missing",
        "expected_revision": 1,
        "replacement": _feedback(profile, idempotency_key="replacement.missing"),
    }
    assert (
        alice.post(
            f"{API}/feedback/feedback.missing/corrections", json=missing_correction
        ).status_code
        == 404
    )

    stale_expected = {
        "idempotency_key": "feedback.correct.stale",
        "expected_revision": 9,
        "replacement": _feedback(profile, idempotency_key="replacement.stale"),
    }
    assert (
        alice.post(f"{API}/feedback/{feedback_id}/corrections", json=stale_expected).status_code
        == 409
    )

    revised_profile = alice.post(
        f"{API}/profiles",
        json=_observation(observation_id="obs.route.2", sample_rate_hz=96_000),
    ).json()
    stale_profile = deepcopy(stale_expected)
    stale_profile["idempotency_key"] = "feedback.correct.old-profile"
    stale_profile["expected_revision"] = 1
    assert (
        alice.post(f"{API}/feedback/{feedback_id}/corrections", json=stale_profile).status_code
        == 409
    )

    wrong_replacement_build = {
        "idempotency_key": "feedback.correct.wrong-build",
        "expected_revision": 1,
        "replacement": _feedback(
            revised_profile,
            idempotency_key="replacement.wrong-build",
            build_id="web.other",
        ),
    }
    assert (
        alice.post(
            f"{API}/feedback/{feedback_id}/corrections", json=wrong_replacement_build
        ).status_code
        == 409
    )


def test_feedback_deletion_rejects_stale_missing_and_conflicting_replay() -> None:
    """Feedback deletion rejects stale revisions, missing records, and divergent replay keys."""
    alice = _as("alice-output")
    profile = alice.post(f"{API}/profiles", json=_observation()).json()
    request = _feedback(profile)
    created = alice.post(f"{API}/feedback", json=request).json()
    feedback_id = created["feedback_id"]
    assert (
        alice.request(
            "DELETE",
            f"{API}/feedback/{feedback_id}",
            json={"idempotency_key": "delete.stale", "expected_revision": 9},
        ).status_code
        == 409
    )
    assert (
        alice.request(
            "DELETE",
            f"{API}/feedback/feedback.missing",
            json={"idempotency_key": "delete.missing", "expected_revision": 1},
        ).status_code
        == 404
    )

    deletion = {"idempotency_key": "delete.current", "expected_revision": 1}
    assert (
        alice.request("DELETE", f"{API}/feedback/{feedback_id}", json=deletion).status_code == 200
    )
    assert (
        alice.request(
            "DELETE",
            f"{API}/feedback/{feedback_id}",
            json={"idempotency_key": "delete.other", "expected_revision": 1},
        ).status_code
        == 409
    )
    assert alice.post(f"{API}/feedback", json=request).status_code == 409


def test_internal_corruption_and_create_races_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed persisted profiles, feedback, and correction results fail closed with conflicts."""
    with pytest.raises(ConsumerOutputConflictError, match="profile is malformed"):
        ConsumerOutputCompatibilityService._profile({})
    with pytest.raises(ConsumerOutputConflictError, match="feedback is malformed"):
        ConsumerOutputCompatibilityService._feedback({})

    with _Session() as db:
        service = ConsumerOutputCompatibilityService(db)
        observation = ConsumerOutputObservation.model_validate(_observation())
        profile = service.record_observation("alice-output", observation)
        request = ConsumerOutputFeedbackInput.model_validate(_feedback(profile.model_dump()))

        monkeypatch.setattr(
            service,
            "_store_if_absent",
            lambda *args, **kwargs: {"deleted": True},
        )
        with pytest.raises(ConsumerOutputConflictError, match="was deleted"):
            service.create_feedback("alice-output", request)

        monkeypatch.setattr(
            service,
            "_store_if_absent",
            lambda *args, **kwargs: {"deleted": False, "create_input": "different"},
        )
        with pytest.raises(ConsumerOutputConflictError, match="different input"):
            service.create_feedback("alice-output", request)

        monkeypatch.setattr(
            service,
            "_mutate",
            lambda *args, **kwargs: {"observation_results": {}},
        )
        later = ConsumerOutputObservation.model_validate(
            _observation(observation_id="obs.corrupt.result")
        )
        with pytest.raises(ConsumerOutputConflictError, match="result is malformed"):
            service.record_observation("alice-output", later)

        correction = ConsumerOutputFeedbackCorrection.model_validate(
            {
                "idempotency_key": "corr.corrupt.1",
                "expected_revision": 1,
                "replacement": _feedback(profile.model_dump(), idempotency_key="repl.corrupt.1"),
            }
        )
        wire = json.dumps(
            correction.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )

        with monkeypatch.context() as mp:
            mp.setattr(
                service,
                "_load_owned",
                lambda *_args, **_kwargs: {
                    "correction_inputs": {correction.idempotency_key: wire},
                    "correction_results": {},
                },
            )
            with pytest.raises(
                ConsumerOutputConflictError, match="stored correction result is malformed"
            ):
                service.correct_feedback("alice-output", "feedback.corrupt", correction)

        orig_load_owned = service._load_owned
        with monkeypatch.context() as mp:
            mp.setattr(
                service,
                "_load_owned",
                lambda entity_type, *args, **kwargs: (
                    {"correction_inputs": {}}
                    if entity_type == "feedback"
                    else orig_load_owned(entity_type, *args, **kwargs)
                ),
            )
            mp.setattr(
                service,
                "_mutate",
                lambda *_args, **_kwargs: {"correction_results": {}},
            )
            with pytest.raises(
                ConsumerOutputConflictError, match="stored correction result is malformed"
            ):
                service.correct_feedback("alice-output", "feedback.corrupt", correction)


def test_blocked_route_stays_blocked_across_contradictory_facts() -> None:
    """Disconnected routes stay blocked and omit render parameters despite other contradictions."""
    response = _as("alice-output").post(
        f"{API}/profiles",
        json=_observation(
            route_state="disconnected",
            permission="denied",
            sample_rate_hz=12_345,
            max_channel_count=4_096,
            output_latency_s=90,
        ),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["adaptation_state"] == "blocked"
    assert body["playback_allowed"] is False
    assert body["render_sample_rate_hz"] is None
    assert body["render_bit_depth"] is None
    assert body["render_channel_count"] is None
    assert set(body["reason_codes"]) >= {
        "route.disconnected",
        "permission.denied",
        "sample_rate.unknown_or_unsupported",
        "channels.unknown_or_contradictory",
        "latency.contradictory",
    }


def test_correct_feedback_cross_worker_races_replay_conflict_and_missing(tmp_path: Path) -> None:
    """SQLite WAL correction races replay exact input, reject conflicts, or 404 on erasure."""
    db_url = sqlite_url_for_path(tmp_path / "feedback-race.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine_a.begin() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine_a)
        session_a_factory = sessionmaker(bind=engine_a, autoflush=False, expire_on_commit=False)
        session_b_factory = sessionmaker(bind=engine_b, autoflush=False, expire_on_commit=False)

        with session_a_factory() as db:
            svc = ConsumerOutputCompatibilityService(db)
            obs = ConsumerOutputObservation.model_validate(_observation())
            profile = svc.record_observation("alice-race", obs)
            fb_in = ConsumerOutputFeedbackInput.model_validate(_feedback(profile.model_dump()))
            created = svc.create_feedback("alice-race", fb_in)

        def _corr(
            key: str, summary: str, expected_rev: int = 1
        ) -> ConsumerOutputFeedbackCorrection:
            repl = _feedback(
                profile.model_dump(),
                idempotency_key=f"repl.{key}",
                summary=summary,
            )
            return ConsumerOutputFeedbackCorrection.model_validate(
                {"idempotency_key": key, "expected_revision": expected_rev, "replacement": repl}
            )

        # Race 1: worker B commits the exact same correction after worker A reads the profile.
        same_corr = _corr("corr.race.same", "Same correction")
        raced_same = {"done": False}
        won_rev: list[int] = []

        def _win_same(
            _conn: Any,
            _cursor: Any,
            _statement: str,
            parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_same["done"] and parameters and "profile" in parameters:
                raced_same["done"] = True
                with session_b_factory() as db_b:
                    won = ConsumerOutputCompatibilityService(db_b).correct_feedback(
                        "alice-race", created.feedback_id, same_corr
                    )
                    won_rev.append(won.current_revision)

        event.listen(engine_a, "after_cursor_execute", _win_same)
        try:
            with session_a_factory() as db_a:
                replayed = ConsumerOutputCompatibilityService(db_a).correct_feedback(
                    "alice-race", created.feedback_id, same_corr
                )
                assert replayed.current_revision == won_rev[0] == 2
        finally:
            event.remove(engine_a, "after_cursor_execute", _win_same)

        # Race 2: worker B commits a different correction under the same idempotency key.
        win_div = _corr("corr.race.div", "Winner correction", expected_rev=2)
        lose_div = _corr("corr.race.div", "Loser correction", expected_rev=2)
        raced_div = {"done": False}

        def _win_div(
            _conn: Any,
            _cursor: Any,
            _statement: str,
            parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_div["done"] and parameters and "profile" in parameters:
                raced_div["done"] = True
                with session_b_factory() as db_b:
                    ConsumerOutputCompatibilityService(db_b).correct_feedback(
                        "alice-race", created.feedback_id, win_div
                    )

        event.listen(engine_a, "after_cursor_execute", _win_div)
        try:
            with (
                session_a_factory() as db_a,
                pytest.raises(
                    ConsumerOutputConflictError,
                    match="correction idempotency key was reused with different input",
                ),
            ):
                ConsumerOutputCompatibilityService(db_a).correct_feedback(
                    "alice-race", created.feedback_id, lose_div
                )
        finally:
            event.remove(engine_a, "after_cursor_execute", _win_div)

        # Race 3: worker B erases the feedback row before worker A mutates it.
        erase_corr = _corr("corr.race.erased", "After erasure", expected_rev=3)
        raced_erase = {"done": False}

        def _erase_feedback(
            _conn: Any,
            _cursor: Any,
            _statement: str,
            parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced_erase["done"] and parameters and "profile" in parameters:
                raced_erase["done"] = True
                with session_b_factory() as db_b:
                    db_b.query(GenericStore).filter(
                        GenericStore.engine == "consumer_output_compatibility",
                        GenericStore.entity_type == "feedback",
                    ).delete()
                    db_b.commit()

        event.listen(engine_a, "after_cursor_execute", _erase_feedback)
        try:
            with (
                session_a_factory() as db_a,
                pytest.raises(
                    ConsumerOutputNotFoundError,
                    match="consumer output feedback not found",
                ),
            ):
                ConsumerOutputCompatibilityService(db_a).correct_feedback(
                    "alice-race", created.feedback_id, erase_corr
                )
        finally:
            event.remove(engine_a, "after_cursor_execute", _erase_feedback)
    finally:
        engine_a.dispose()
        engine_b.dispose()
