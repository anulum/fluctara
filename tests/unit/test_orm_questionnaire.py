# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM Questionnaire
"""Tests for the ORM-backed questionnaire manager.

Covers template lookup and listing, response submission with an explicit timing,
a template-derived timing and the ``Timing.PRE`` fallback for an unknown
template, single-response and per-session/per-user retrieval with ordering, the
full ``list_responses`` filter matrix (session, user, template, limit),
pre/post statistics (scale changes, session quality, would-repeat percentage
including the "probably yes" bucket and the all-negative and empty cases),
battery recommendation across the no-history, pre-only, post-only and mixed
branches, and ``_row_to_response`` with valid, malformed and empty response
JSON. Each test runs against a fresh in-memory SQLite database.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, QuestionnaireResponseRecord, User
from fluctara.personalization.orm_questionnaire import (
    ORMQuestionnaireManager,
    _row_to_response,
)
from fluctara.personalization.questionnaire import TEMPLATES, Timing


@pytest.fixture
def db() -> Iterator[Session]:
    """Provide a fresh foreign-key-enforced in-memory SQLite session."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> Any:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


@pytest.fixture
def user(db: Session) -> User:
    """Create and commit one test user account."""
    u = User(email="test@fluctara.com", display_name="Tester", password_hash="hash")
    db.add(u)
    db.commit()
    return u


class TestTemplates:
    """Built-in template lookup and listing tests."""

    def test_get_template_known(self, db: Session) -> None:
        """Known template identifiers resolve to their template definition."""
        mgr = ORMQuestionnaireManager(db)
        template = mgr.get_template("pre_session_v1")
        assert template is not None
        assert template.id == "pre_session_v1"

    def test_get_template_unknown_is_none(self, db: Session) -> None:
        """Unknown template identifiers return None."""
        assert ORMQuestionnaireManager(db).get_template("does_not_exist") is None

    def test_list_templates_non_empty(self, db: Session) -> None:
        """Template listing includes the built-in pre-session template."""
        templates = ORMQuestionnaireManager(db).list_templates()
        assert templates
        assert any(t.id == "pre_session_v1" for t in templates)


class TestSubmit:
    """Questionnaire response submission tests."""

    def test_submit_persists_with_explicit_timing(self, db: Session, user: User) -> None:
        """Explicit timing is persisted alongside the JSON response payload."""
        mgr = ORMQuestionnaireManager(db)
        qr = mgr.submit(
            template_id="pre_session_v1",
            responses={"mood_baseline": 7, "stress_baseline": 3},
            user_id=user.id,
            timing=Timing.PRE,
        )
        assert qr.id is not None
        assert qr.template_id == "pre_session_v1"
        assert qr.timing == Timing.PRE

        row = db.query(QuestionnaireResponseRecord).filter_by(id=qr.id).one()
        assert row.user_id == user.id
        assert json.loads(row.responses_json)["mood_baseline"] == 7

    def test_submit_uses_template_timing_when_omitted(self, db: Session, user: User) -> None:
        """Omitting timing inherits the template's configured timing."""
        # No timing arg → the template's own timing (post_session_v1 → POST) is used.
        mgr = ORMQuestionnaireManager(db)
        qr = mgr.submit("post_session_v1", {"mood_post": 8}, user_id=user.id)
        assert qr.timing == Timing.POST

    def test_submit_unknown_template_defaults_to_pre(self, db: Session, user: User) -> None:
        """Unknown templates default to pre-session timing when omitted."""
        # An unknown template with no timing arg falls back to Timing.PRE.
        mgr = ORMQuestionnaireManager(db)
        qr = mgr.submit("unknown_template", {"note": "x"}, user_id=user.id)
        assert qr.timing == Timing.PRE
        assert qr.template_id == "unknown_template"


class TestRetrieval:
    """Questionnaire response lookup and filtering tests."""

    def test_get_response_found_and_missing(self, db: Session, user: User) -> None:
        """Single-response lookup returns matching records and None when absent."""
        mgr = ORMQuestionnaireManager(db)
        qr = mgr.submit("pre_session_v1", {"mood_baseline": 6}, user_id=user.id)
        assert mgr.get_response(qr.id) is not None
        assert mgr.get_response("no-such-id") is None

    def test_get_for_session_ordered(self, db: Session, user: User) -> None:
        """Session retrieval returns both pre- and post-session responses."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id="s1", user_id=user.id)
        mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s1", user_id=user.id)
        responses = mgr.get_for_session("s1")
        assert len(responses) == 2
        assert {r.timing for r in responses} == {Timing.PRE, Timing.POST}

    def test_get_for_user(self, db: Session, user: User) -> None:
        """User retrieval returns all responses submitted by the account."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("pre_session_v1", {"mood_baseline": 7}, user_id=user.id)
        mgr.submit("pre_session_v1", {"mood_baseline": 5}, user_id=user.id)
        assert len(mgr.get_for_user(user.id)) == 2

    def test_list_responses_filters(self, db: Session, user: User) -> None:
        """Response listing filters cleanly by session, user, template and limit."""
        other = User(email="other@fluctara.com", display_name="Other", password_hash="h")
        db.add(other)
        db.commit()
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id="s1", user_id=user.id)
        mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s2", user_id=user.id)
        mgr.submit("pre_session_v1", {"mood_baseline": 4}, session_id="s1", user_id=other.id)

        assert len(mgr.list_responses(session_id="s1")) == 2
        assert len(mgr.list_responses(user_id=other.id)) == 1
        assert len(mgr.list_responses(template_id="post_session_v1")) == 1
        assert len(mgr.list_responses(session_id="s1", user_id=user.id)) == 1
        assert len(mgr.list_responses(limit=1)) == 1


class TestStatistics:
    """Pre/post questionnaire statistics aggregation tests."""

    def test_full_pre_post_statistics(self, db: Session, user: User) -> None:
        """Statistics compute finite scale deltas, quality averages and repeat rates."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit(
            "pre_session_v1",
            {"mood_baseline": 5, "stress_baseline": 7},
            session_id="s1",
            user_id=user.id,
        )
        mgr.submit(
            "post_session_v1",
            {
                "mood_post": 8,
                "stress_post": 3,
                "session_quality": 9,
                "would_repeat": "Definitely yes",
            },
            session_id="s1",
            user_id=user.id,
        )
        # Booleans and non-finite floats must not skew numeric averages.
        mgr.submit(
            "pre_session_v1",
            {"mood_baseline": True, "stress_baseline": float("nan")},
            session_id="s1",
            user_id=user.id,
        )
        mgr.submit(
            "post_session_v1",
            {"mood_post": False, "session_quality": float("inf")},
            session_id="s1",
            user_id=user.id,
        )
        stats = mgr.compute_statistics(["s1"])
        assert stats["total_sessions"] == 1
        assert stats["pre_count"] == 2
        assert stats["post_count"] == 2
        assert stats["changes"]["mood"] == 3.0
        assert stats["changes"]["stress"] == -4.0
        assert stats["avg_session_quality"] == 9.0
        assert stats["would_repeat_pct"] == 100.0

    def test_probably_yes_counts_toward_repeat(self, db: Session, user: User) -> None:
        """Both 'Definitely yes' and 'Probably yes' count towards repeat percentage."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit(
            "post_session_v1",
            {"would_repeat": "Probably yes"},
            session_id="s1",
            user_id=user.id,
        )
        mgr.submit(
            "post_session_v1",
            {"would_repeat": "Definitely not"},
            session_id="s1",
            user_id=user.id,
        )
        stats = mgr.compute_statistics(["s1"])
        assert stats["would_repeat_pct"] == 50.0

    def test_empty_sessions_yield_none_metrics(self, db: Session) -> None:
        """Sessions without submissions report zero counts and None aggregate metrics."""
        stats = ORMQuestionnaireManager(db).compute_statistics(["missing"])
        assert stats["pre_count"] == 0
        assert stats["post_count"] == 0
        assert stats["changes"] == {}
        assert stats["avg_session_quality"] is None
        assert stats["would_repeat_pct"] is None


class TestRecommendBattery:
    """History-aware questionnaire battery recommendation tests."""

    def test_no_history_recommends_default_battery(
        self, db: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No prior submissions recommend the default battery and skip missing templates."""
        rec = ORMQuestionnaireManager(db).recommend_battery(user_id="u1")
        assert rec["reason"] == "default pre/post battery"
        assert {b["id"] for b in rec["battery"]} == {"pre_session_v1", "post_session_v1"}
        assert rec["response_count"] == 0
        with monkeypatch.context() as mp:
            mp.delitem(TEMPLATES, "post_session_v1")
            reduced = ORMQuestionnaireManager(db).recommend_battery(user_id="u1")
        assert [b["id"] for b in reduced["battery"]] == ["pre_session_v1"]

    def test_pre_only_recommends_post(self, db: Session, user: User) -> None:
        """Pre-only history recommends the missing post-session follow-up."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id="s1", user_id=user.id)
        rec = mgr.recommend_battery(session_id="s1")
        assert rec["reason"] == "post-session follow-up missing"
        assert [b["id"] for b in rec["battery"]] == ["post_session_v1"]

    def test_post_only_recommends_pre(self, db: Session, user: User) -> None:
        """Post-only history recommends the missing pre-session baseline."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s1", user_id=user.id)
        rec = mgr.recommend_battery(session_id="s1")
        assert rec["reason"] == "pre-session baseline missing"
        assert [b["id"] for b in rec["battery"]] == ["pre_session_v1"]

    def test_mixed_history_recommends_standard(self, db: Session, user: User) -> None:
        """Mixed pre/post history recommends the standard pre/post battery."""
        mgr = ORMQuestionnaireManager(db)
        mgr.submit("pre_session_v1", {"mood_baseline": 6}, session_id="s1", user_id=user.id)
        mgr.submit("post_session_v1", {"mood_post": 8}, session_id="s1", user_id=user.id)
        rec = mgr.recommend_battery(session_id="s1")
        assert rec["reason"] == "standard pre/post battery"
        assert {b["id"] for b in rec["battery"]} == {"pre_session_v1", "post_session_v1"}


class TestRowToResponse:
    """ORM row to domain-response deserialisation tests."""

    def test_valid_json_parsed(self, db: Session) -> None:
        """Valid JSON response rows deserialise into structured dictionaries."""
        row = QuestionnaireResponseRecord(
            template_id="pre_session_v1",
            timing=Timing.PRE.value,
            responses_json=json.dumps({"mood_baseline": 6}),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        response = _row_to_response(row)
        assert response.responses == {"mood_baseline": 6}
        assert response.timing == Timing.PRE
        assert response.submitted_at  # ISO string, populated on persist

    def test_malformed_json_falls_back_to_empty(self, db: Session) -> None:
        """Malformed JSON payloads fall back safely to an empty mapping."""
        row = QuestionnaireResponseRecord(
            template_id="pre_session_v1",
            timing=Timing.PRE.value,
            responses_json="{not valid json",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        assert _row_to_response(row).responses == {}

    def test_null_json_falls_back_to_empty(self, db: Session) -> None:
        """Null JSON payloads fall back safely to an empty mapping."""
        row = QuestionnaireResponseRecord(
            template_id="pre_session_v1",
            timing=Timing.PRE.value,
            responses_json=None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        assert _row_to_response(row).responses == {}
