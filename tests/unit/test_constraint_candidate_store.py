# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Constraint Candidate Store Tests
"""Immutable replay, BOLA, package custody, and playback digest tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.personalization.constraint_candidate_store as candidate_store_module
from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    migrate_protocol_package_v0,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, ConstraintCandidateRecord
from fluctara.personalization.constraint_candidate_store import (
    PLAYBACK_TEMPLATE_MEDIA_TYPE,
    ConstraintCandidateBindingError,
    ConstraintCandidateConflictError,
    ConstraintCandidateNotFoundError,
    ConstraintCandidateStore,
)
from fluctara.personalization.constraint_contracts import (
    ConstraintCandidate,
    ConstraintCandidateRegistration,
)
from fluctara.personalization.substitution_atlas import load_accessibility_substitution_atlas
from fluctara.protocols.templates import protocol_template_sha256

FIXTURE = Path("tests/fixtures/protocol_package_v1_examples.json")

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db() -> Iterator[Session]:
    """Provide a clean in-memory SQLAlchemy session for each test."""
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    with _Session() as session:
        yield session


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    """Load shared protocol-package v1 example fixtures."""
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _candidate(
    examples: dict[str, Any], *, candidate_id: str = "candidate.audio"
) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "programme_id": "programme.focus",
        "programme_version": "1.0.0",
        "qualification_id": "qualification.audio.1",
        "package": examples["package_v1"],
    }


def _visual_candidate(examples: dict[str, Any]) -> ConstraintCandidate:
    package = deepcopy(examples["legacy_v0"])
    package["package_id"] = "package.visual.focus"
    package["compatibility"]["bindings"][0]["capability_channel_id"] = "visual.output"
    channel = package["ir_template"]["channels"][0]
    channel["modality_id"] = "visual_display"
    channel["site"] = {
        "site_id": "eyes",
        "laterality": "bilateral",
        "placement": "display",
        "reference_frame": "subject",
    }
    channel["route"] = {
        "device_profile_id": "device.audio.1",
        "setup_profile_id": "setup-visual-1",
        "actuator_id": "display",
        "physical_channel_ids": ["visual.output"],
        "calibration_ref": "cal-visual-1",
    }
    return ConstraintCandidate(
        candidate_id="candidate.visual-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.visual.1",
        package=migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(package)),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.audio-to-visual",),
    )


def _text_candidate(examples: dict[str, Any]) -> ConstraintCandidate:
    package = deepcopy(examples["legacy_v0"])
    package["package_id"] = "package.text.focus"
    channel = package["ir_template"]["channels"][0]
    channel.update(
        {
            "delivery_mode": "non_actuating_artifact",
            "qualification_state": "unqualified_output",
            "route": None,
            "command_ttl_ns": None,
        }
    )
    package["compatibility"]["bindings"] = []
    return ConstraintCandidate(
        candidate_id="candidate.text-substitution",
        programme_id="programme.focus",
        programme_version="1.0.0",
        qualification_id="qualification.text.1",
        package=migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(package)),
        sensory_tags=("non_stimulatory", "text"),
        substitution_for=("audio_air",),
        substitution_recipe_ids=("alternative.sensory-to-text",),
    )


def _registration(
    examples: dict[str, Any],
    *,
    key: str = "candidate.register.1",
    candidate_id: str = "candidate.audio",
) -> ConstraintCandidateRegistration:
    return ConstraintCandidateRegistration(
        idempotency_key=key,
        display_name="Calibrated audio",
        candidate=ConstraintCandidate.model_validate(
            _candidate(examples, candidate_id=candidate_id)
        ),
    )


def _playback_registration(examples: dict[str, Any]) -> ConstraintCandidateRegistration:
    package = deepcopy(examples["package_v1"])
    package.pop("package_sha256", None)
    package.pop("signature", None)
    package["schema"] = "fluctara.protocol-package.v0"
    package["assets"] = [
        {
            "asset_id": "template.instant-calm",
            "media_type": PLAYBACK_TEMPLATE_MEDIA_TYPE,
            "sha256": protocol_template_sha256("instant_calm"),
            "size_bytes": 1,
        }
    ]
    authenticated = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(package))
    candidate = _candidate(examples)
    candidate["package"] = authenticated.model_dump(mode="json", by_alias=True)
    return ConstraintCandidateRegistration(
        idempotency_key="candidate.playback.1",
        display_name="Instant calm calibrated audio",
        candidate=ConstraintCandidate.model_validate(candidate),
        playback_template_id="instant_calm",
        playback_asset_id="template.instant-calm",
    )


def test_registration_is_immutable_replayable_and_package_free(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Candidate registration replays idempotently, stays immutable and omits package bodies."""
    now = datetime(2026, 8, 11, 12, 0, tzinfo=UTC)
    store = ConstraintCandidateStore(db, now=lambda: now)
    request = _registration(examples)
    first = store.register("alice", request)
    replay = ConstraintCandidateStore(db).register("alice", request)
    assert replay == first
    assert first.model_dump().keys().isdisjoint({"candidate", "package"})
    assert first.modality_ids == ("audio_air",)
    assert db.query(ConstraintCandidateRecord).count() == 1

    with pytest.raises(ConstraintCandidateConflictError, match="idempotency key"):
        store.register(
            "alice",
            request.model_copy(update={"display_name": "Changed after registration"}),
        )
    with pytest.raises(ConstraintCandidateConflictError, match="immutable"):
        store.register(
            "alice",
            request.model_copy(update={"idempotency_key": "candidate.register.2"}),
        )


def test_owner_scope_hides_candidate_packages(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Candidate packages stay owner-scoped and unrepairable stored JSON fails closed."""
    store = ConstraintCandidateStore(db)
    request = _registration(examples)
    store.register("alice", request)
    assert store.list_summaries("bob") == ()
    with pytest.raises(ConstraintCandidateNotFoundError, match="not found"):
        store.load_candidates("bob", (request.candidate.candidate_id,))
    loaded = ConstraintCandidateStore(db).load_candidates(
        "alice", (request.candidate.candidate_id,)
    )
    assert loaded == (request.candidate,)

    stored_row = db.query(ConstraintCandidateRecord).one()
    original_json = stored_row.registration_json
    malformed_rows = (
        "[]",
        '{"candidate": "bad"}',
        '{"candidate": {"adaptation_preferences": "bad"}}',
        (
            '{"candidate": {"adaptation_preferences": '
            '["bad", {"conservative_value": 0.01, "standard_value": 0.02}]}}'
        ),
    )
    for raw in malformed_rows:
        stored_row.registration_json = raw
        db.commit()
        with pytest.raises(ValidationError):
            store.list_summaries("alice")
    stored_row.registration_json = original_json
    db.commit()
    assert store.load_candidates("alice", (request.candidate.candidate_id,)) == (request.candidate,)


def test_playback_requires_exact_template_asset_digest(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Playback registration binds strictly to the matching built-in template digest."""
    request = _playback_registration(examples)
    summary = ConstraintCandidateStore(db).register("alice", request)
    assert summary.playback_template_id == "instant_calm"
    assert summary.playback_template_sha256 == protocol_template_sha256("instant_calm")

    bad = request.model_copy(
        update={
            "idempotency_key": "candidate.playback.bad",
            "candidate": request.candidate.model_copy(
                update={"candidate_id": "candidate.audio.bad"}
            ),
            "playback_template_id": "power_nap",
        }
    )
    with pytest.raises(ConstraintCandidateBindingError, match="does not authenticate"):
        ConstraintCandidateStore(db).register("alice", bad)


def test_template_drift_revokes_playback_without_revoking_compilation(
    db: Session,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Template digest drift clears playback metadata while preserving compilation access."""
    request = _playback_registration(examples)
    store = ConstraintCandidateStore(db)
    assert store.register("alice", request).playback_template_id == "instant_calm"
    monkeypatch.setattr(
        candidate_store_module,
        "protocol_template_sha256",
        lambda _protocol_id: "0" * 64,
    )
    summary = store.list_summaries("alice")[0]
    assert summary.playback_template_id is None
    assert summary.playback_template_sha256 is None
    assert store.load_candidates("alice", (request.candidate.candidate_id,)) == (request.candidate,)


def test_reviewed_substitution_binding_is_preserved_in_package_free_summary(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Reviewed substitution bindings stay visible in package-free summaries and loaded models."""
    candidate = _visual_candidate(examples)
    request = ConstraintCandidateRegistration(
        idempotency_key="candidate.visual-substitution.1",
        display_name="Reviewed visual alternative",
        candidate=candidate,
    )
    summary = ConstraintCandidateStore(
        db,
        now=lambda: datetime(2026, 8, 28, 2, tzinfo=UTC),
    ).register("alice", request)
    assert summary.modality_ids == ("visual_display",)
    assert summary.substitution_recipe_ids == ("alternative.audio-to-visual",)
    assert ConstraintCandidateStore(db).load_candidates("alice", (candidate.candidate_id,)) == (
        candidate,
    )


def test_non_stimulatory_text_binding_has_no_live_target_modality(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Non-stimulatory text substitutions record empty live modalities and recipe identity."""
    candidate = _text_candidate(examples)
    summary = ConstraintCandidateStore(
        db,
        now=lambda: datetime(2026, 8, 28, 2, tzinfo=UTC),
    ).register(
        "alice",
        ConstraintCandidateRegistration(
            idempotency_key="candidate.text-substitution.1",
            display_name="Non-stimulatory text alternative",
            candidate=candidate,
        ),
    )
    assert summary.modality_ids == ()
    assert summary.substitution_recipe_ids == ("alternative.sensory-to-text",)


@pytest.mark.parametrize(
    ("case_id", "updates", "message"),
    [
        (
            "unknown",
            {"substitution_recipe_ids": ("alternative.absent",)},
            "unknown substitution recipe",
        ),
        (
            "source",
            {"substitution_for": ("tactile_local",)},
            "does not cover every replaced modality",
        ),
        (
            "target",
            {"substitution_recipe_ids": ("alternative.audio-to-tactile",)},
            "does not cover every target modality",
        ),
    ],
)
def test_invalid_substitution_bindings_are_rejected_before_storage(
    db: Session,
    examples: dict[str, Any],
    case_id: str,
    updates: dict[str, object],
    message: str,
) -> None:
    """Unknown recipes and uncovered source or target modalities fail closed before commit."""
    candidate = _visual_candidate(examples).model_copy(update=updates)
    request = ConstraintCandidateRegistration(
        idempotency_key=f"candidate.invalid.{case_id}",
        display_name="Invalid alternative",
        candidate=candidate,
    )
    with pytest.raises(ConstraintCandidateBindingError, match=message):
        ConstraintCandidateStore(
            db,
            now=lambda: datetime(2026, 8, 28, 2, tzinfo=UTC),
        ).register("alice", request)
    assert db.query(ConstraintCandidateRecord).count() == 0


@pytest.mark.parametrize(
    ("case_id", "recipe_id", "recipe_updates", "message"),
    [
        (
            "non-stimulatory-live",
            "alternative.sensory-to-text",
            {},
            "non-stimulatory substitution recipe cannot bind a live target modality",
        ),
        (
            "required-tag",
            "alternative.audio-to-visual",
            {"required_target_tags": ("reviewed_visual_setup",)},
            "missing a required target tag",
        ),
        (
            "safety-policy",
            "alternative.audio-to-visual",
            {"safety_policy_sha256": "0" * 64},
            "safety policy does not match the package",
        ),
    ],
)
def test_recipe_target_tags_and_policy_are_validated_before_storage(
    db: Session,
    examples: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    case_id: str,
    recipe_id: str,
    recipe_updates: dict[str, object],
    message: str,
) -> None:
    """Substitution validation enforces non-stimulatory bounds, target tags and safety policy."""
    atlas = load_accessibility_substitution_atlas()
    recipes = tuple(
        recipe.model_copy(update=recipe_updates) if recipe.recipe_id == recipe_id else recipe
        for recipe in atlas.recipes
    )
    monkeypatch.setattr(
        candidate_store_module,
        "load_accessibility_substitution_atlas",
        lambda: atlas.model_copy(update={"recipes": recipes}),
    )
    candidate = _visual_candidate(examples).model_copy(
        update={"substitution_recipe_ids": (recipe_id,)}
    )
    request = ConstraintCandidateRegistration(
        idempotency_key=f"candidate.invalid.{case_id}",
        display_name="Invalid reviewed alternative",
        candidate=candidate,
    )
    with pytest.raises(ConstraintCandidateBindingError, match=message):
        ConstraintCandidateStore(
            db,
            now=lambda: datetime(2026, 8, 28, 2, tzinfo=UTC),
        ).register("alice", request)
    assert db.query(ConstraintCandidateRecord).count() == 0


def test_list_summaries_filters_by_programme_id_and_version(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Summary listing filters by programme_id, programme_version or both."""
    store = ConstraintCandidateStore(db)
    base_audio = _candidate(examples, candidate_id="candidate.focus.v1")
    focus_v2 = {
        **_candidate(examples, candidate_id="candidate.focus.v2"),
        "programme_version": "2.0.0",
    }
    calm_v1 = {
        **_candidate(examples, candidate_id="candidate.calm.v1"),
        "programme_id": "programme.calm",
    }
    for key, payload in (
        ("key.focus.v1", base_audio),
        ("key.focus.v2", focus_v2),
        ("key.calm.v1", calm_v1),
    ):
        store.register(
            "alice",
            ConstraintCandidateRegistration(
                idempotency_key=key,
                display_name=key,
                candidate=ConstraintCandidate.model_validate(payload),
            ),
        )

    assert [
        s.candidate_id for s in store.list_summaries("alice", programme_id="programme.focus")
    ] == [
        "candidate.focus.v1",
        "candidate.focus.v2",
    ]
    assert [s.candidate_id for s in store.list_summaries("alice", programme_version="2.0.0")] == [
        "candidate.focus.v2",
    ]
    assert [
        s.candidate_id
        for s in store.list_summaries(
            "alice", programme_id="programme.focus", programme_version="1.0.0"
        )
    ] == ["candidate.focus.v1"]


def test_playback_binding_refuses_unknown_template_absent_asset_and_wrong_media_type(
    db: Session,
    examples: dict[str, Any],
) -> None:
    """Playback registration refuses unknown templates, missing assets and wrong media types."""
    store = ConstraintCandidateStore(db)
    base = _playback_registration(examples)

    unknown_template = base.model_copy(
        update={
            "idempotency_key": "candidate.playback.unknown-template",
            "candidate": base.candidate.model_copy(
                update={"candidate_id": "candidate.audio.unknown-template"}
            ),
            "playback_template_id": "template_not_in_catalogue",
        }
    )
    with pytest.raises(
        ConstraintCandidateBindingError,
        match="playback template is not in the built-in catalogue",
    ):
        store.register("alice", unknown_template)

    missing_asset = base.model_copy(
        update={
            "idempotency_key": "candidate.playback.missing-asset",
            "candidate": base.candidate.model_copy(
                update={"candidate_id": "candidate.audio.missing-asset"}
            ),
            "playback_asset_id": "template.absent",
        }
    )
    with pytest.raises(
        ConstraintCandidateBindingError,
        match="playback asset is not present in the protocol package",
    ):
        store.register("alice", missing_asset)

    wrong_media_pkg = deepcopy(examples["package_v1"])
    wrong_media_pkg.pop("package_sha256", None)
    wrong_media_pkg.pop("signature", None)
    wrong_media_pkg["schema"] = "fluctara.protocol-package.v0"
    wrong_media_pkg["assets"] = [
        {
            "asset_id": "template.instant-calm",
            "media_type": "application/octet-stream",
            "sha256": protocol_template_sha256("instant_calm"),
            "size_bytes": 1,
        }
    ]
    wrong_media_candidate = _candidate(examples, candidate_id="candidate.audio.wrong-media")
    wrong_media_candidate["package"] = migrate_protocol_package_v0(
        LegacyProtocolPackageV0.model_validate(wrong_media_pkg)
    ).model_dump(mode="json", by_alias=True)
    wrong_media = ConstraintCandidateRegistration(
        idempotency_key="candidate.playback.wrong-media",
        display_name="Wrong asset media type",
        candidate=ConstraintCandidate.model_validate(wrong_media_candidate),
        playback_template_id="instant_calm",
        playback_asset_id="template.instant-calm",
    )
    with pytest.raises(
        ConstraintCandidateBindingError,
        match="playback asset does not declare the protocol-template media type",
    ):
        store.register("alice", wrong_media)
    assert db.query(ConstraintCandidateRecord).count() == 0


def test_register_surfaces_integrity_conflict_when_concurrent_worker_commits_first(
    tmp_path: Path,
    examples: dict[str, Any],
) -> None:
    """A cross-worker SQLite unique-constraint race rolls back and raises conflict."""
    db_url = sqlite_url_for_path(tmp_path / "candidate-race.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        with engine_a.begin() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(engine_a)
        session_factory_a = sessionmaker(bind=engine_a, autoflush=False, expire_on_commit=False)
        session_factory_b = sessionmaker(bind=engine_b, autoflush=False, expire_on_commit=False)

        winning_request = _registration(
            examples,
            key="candidate.race.winner",
            candidate_id="candidate.audio.raced",
        )
        losing_request = _registration(
            examples,
            key="candidate.race.loser",
            candidate_id="candidate.audio.raced",
        )
        raced = {"done": False}

        def _commit_winning_worker(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not raced["done"] and statement.lstrip().upper().startswith(
                "INSERT INTO CONSTRAINT_CANDIDATES"
            ):
                raced["done"] = True
                with session_factory_b() as session_b:
                    ConstraintCandidateStore(session_b).register("alice", winning_request)

        event.listen(engine_a, "before_cursor_execute", _commit_winning_worker)
        try:
            with session_factory_a() as session_a:
                store_a = ConstraintCandidateStore(session_a)
                with pytest.raises(
                    ConstraintCandidateConflictError,
                    match="candidate identity or idempotency key already exists",
                ):
                    store_a.register("alice", losing_request)
                summaries = store_a.list_summaries("alice")
                assert [s.candidate_id for s in summaries] == ["candidate.audio.raced"]
        finally:
            event.remove(engine_a, "before_cursor_execute", _commit_winning_worker)
    finally:
        engine_a.dispose()
        engine_b.dispose()
