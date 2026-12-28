# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol selection from real session inputs
"""Exercise explicit choices, per-account twins, outcome history and goal fallbacks."""

from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.evs.scorer import EVSScorer
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.sessions.models import SessionGoal
from fluctara.sessions.orchestrator import SessionOrchestrator
from fluctara.voiceai.suite import VoiceAI
from tests.unit._session_signals import adapt


def _choose(session: SessionOrchestrator, goal: SessionGoal, request: str | None = None) -> str:
    """Reach the selection point and compare the running protocol with the final record."""
    adapt(session, goal=goal, protocol_id=request)
    chosen = session.status()["protocol_id"]
    assert isinstance(chosen, str)
    summary = session.abort()
    assert summary["protocol_id"] == chosen
    assert summary["goal"] == goal.value
    return chosen


@pytest.mark.parametrize(
    ("goal", "expected"),
    [
        (SessionGoal.FOCUS, "deep_focus"),
        (SessionGoal.RELAX, "instant_calm"),
        (SessionGoal.SLEEP, "deep_sleep"),
        (SessionGoal.MEDITATE, "zen_meditation"),
        (SessionGoal.CUSTOM, "instant_calm"),
    ],
)
def test_protocol_auto_selection_from_goal(goal: SessionGoal, expected: str) -> None:
    """Each goal selects its own catalogue protocol without a recommendation."""
    assert _choose(SessionOrchestrator(), goal) == expected


def test_protocol_explicit_selection() -> None:
    """A retired identifier survives and an unrecognised target starts at 10 Hz."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)
    adapt(session, goal=SessionGoal.SLEEP, protocol_id="custom_proto")
    assert session.status()["protocol_id"] == "custom_proto"
    assert scorer.target_hz == 10.0
    assert session.abort()["protocol_id"] == "custom_proto"


@pytest.mark.parametrize("owner", ["account-a", "account-b", "unseen", None])
def test_protocol_voiceai_digital_twin(owner: str | None) -> None:
    """Two accounts sharing a voice store never select each other's recommendations."""
    voice = VoiceAI()
    first = voice.update_twin("account-a", stress=0.8)
    second = voice.update_twin("account-b", sleep_quality=0.1)
    assert first.recommended_protocol != second.recommended_protocol
    choices = {"account-a": first.recommended_protocol, "account-b": second.recommended_protocol}
    session = SessionOrchestrator(account_id=owner)
    session.configure(voiceai=voice)
    expected = "deep_focus" if owner is None else choices.get(owner, "deep_focus")
    assert _choose(session, SessionGoal.FOCUS) == expected


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param('{"mood": "calm"}', id="missing-field"),
        pytest.param('{"recommended_protocol": ""}', id="empty-name"),
        pytest.param("{}", id="empty-record"),
        pytest.param("{", id="truncated-json"),
        pytest.param(None, id="absent-table"),
    ],
)
def test_unusable_stored_twin_leaves_the_goal_available(tmp_path: Path, stored: str | None) -> None:
    """Exercise lookup failures and older rows in the actual SQLite voice store."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "twins.sqlite"))
    try:
        with Session(engine) as db:
            voice = VoiceAI(db=db)
            if stored is None:
                with pytest.raises(OperationalError):
                    voice.get_twin("account-a")
                db.rollback()
            else:
                Base.metadata.tables["generic_store"].create(engine)
                db.add(
                    GenericStore(
                        engine="voiceai",
                        entity_type="twin",
                        entity_id="account-a",
                        user_id="account-a",
                        data_json=stored,
                    )
                )
                db.commit()
                if stored == "{":
                    with pytest.raises(json.JSONDecodeError):
                        voice.get_twin("account-a")
                else:
                    assert voice.get_twin("account-a") == (json.loads(stored) or None)
            session = SessionOrchestrator(account_id="account-a")
            session.configure(voiceai=voice)
            assert _choose(session, SessionGoal.FOCUS) == "deep_focus"
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("grade", "expected"), [(None, "instant_calm"), ("B", "deep_focus"), ("F", "gentle_relax")]
)
def test_protocol_selection_via_recommender(grade: str | None, expected: str) -> None:
    """The real recommender supplies a default even for an empty history."""
    session = SessionOrchestrator()
    recommender = ProtocolRecommender()
    with closing(OutcomeTracker()) as tracker:
        if grade is not None:
            for _ in range(3):
                tracker.record("zen_meditation", 60.0, evs_grade=grade)
        recommendations = recommender.recommend(tracker.list_recent(5))
        assert recommendations[0]["protocol_id"] == expected
        session.configure(outcome_tracker=tracker, recommender=recommender)
        assert _choose(session, SessionGoal.SLEEP) == expected
        assert tracker.list_recent(1)[0].protocol_id == expected


@pytest.mark.parametrize("with_tracker", [True, False])
def test_without_a_recommendation_the_goal_decides(with_tracker: bool) -> None:
    """The recommendation path needs both the tracker and the recommender."""
    session = SessionOrchestrator()
    with closing(OutcomeTracker()) as tracker:
        if with_tracker:
            session.configure(outcome_tracker=tracker)
        else:
            session.configure(recommender=ProtocolRecommender())
        assert _choose(session, SessionGoal.SLEEP) == "deep_sleep"


@pytest.mark.parametrize("request_id", [None, "deep_focus"])
def test_protocol_priority_with_a_twin_and_history(request_id: str | None) -> None:
    """Explicit choice wins over the account's twin, and the twin wins over history."""
    voice = VoiceAI()
    twin = voice.update_twin("account-a", stress=0.95)
    session = SessionOrchestrator(account_id="account-a")
    with closing(OutcomeTracker()) as tracker:
        recommender = ProtocolRecommender()
        assert recommender.recommend([])[0]["protocol_id"] == "instant_calm"
        session.configure(voiceai=voice, recommender=recommender, outcome_tracker=tracker)
        expected = request_id or twin.recommended_protocol
        assert _choose(session, SessionGoal.SLEEP, request_id) == expected
        [record] = tracker.list_recent()
        assert record.protocol_id == expected
