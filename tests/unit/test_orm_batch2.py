# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Batch 2 ORM engines: community, gamification, marketplace, collab."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.collab.orm_engine import ORMCollabEngine
from fluctara.community.orm_engine import ORMCommunityEngine
from fluctara.db.models import Base
from fluctara.gamification.orm_engine import ORMGamificationEngine
from fluctara.marketplace.orm_engine import ORMMarketplaceEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- ORMCommunityEngine ---


def test_community_share_protocol():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    p = eng.share_protocol("u1", "alice", {"name": "My Focus Protocol", "parameters": {"hz": 10.0}})
    assert p["name"] == "My Focus Protocol"
    assert p["creator_id"] == "u1"
    db.close()


def test_community_list_protocols():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    eng.share_protocol("u1", "alice", {"name": "A"})
    eng.share_protocol("u2", "bob", {"name": "B"})
    assert len(eng.browse_protocols()) == 2
    db.close()


def test_community_group_session():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    s = eng.create_group_session("u1", "alice", {"title": "protocol_focus"})
    assert s["host_id"] == "u1"
    assert "u1" in s["participants"]
    db.close()


def test_community_join_group():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    s = eng.create_group_session("u1", "alice", {})
    result = eng.join_group_session(s["session_id"], "u2")
    assert result is not None
    assert "u2" in result["participants"]
    db.close()


def test_community_challenge():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    c = eng.create_challenge("u1", {"title": "7-Day Streak", "goal_value": 7})
    assert c["goal_value"] == 7
    result = eng.join_challenge(c["challenge_id"], "u1")
    assert "u1" in result["participants"]
    db.close()


def test_community_profile_and_follow():
    db = _db()
    eng = ORMCommunityEngine(db=db)
    eng.create_profile("u1", "Alice", extras={"bio": "Meditator"})
    p = eng.get_profile("u1")
    assert p["display_name"] == "Alice"
    result = eng.follow_user("u1", "u2")
    assert result["status"] == "followed"
    db.close()


# --- ORMGamificationEngine ---


def test_gamification_progress():
    db = _db()
    eng = ORMGamificationEngine(db=db)
    p = eng.get_progress("u1")
    assert p["xp"] == 0
    assert p["level"] == 1
    db.close()


def test_gamification_add_xp():
    db = _db()
    eng = ORMGamificationEngine(db=db)
    p = eng.add_xp("u1", 500)
    assert p["xp"] == 500
    p = eng.add_xp("u1", 600)
    assert p["xp"] == 1100
    assert p["level"] == 2
    db.close()


def test_gamification_achievement():
    db = _db()
    eng = ORMGamificationEngine(db=db)
    a = eng.award_achievement("u1", "first_session", "First Session")
    assert a["name"] == "First Session"
    achievements = eng.get_achievements("u1")
    assert len(achievements) == 1
    db.close()


def test_gamification_streak():
    db = _db()
    eng = ORMGamificationEngine(db=db)
    for _ in range(5):
        p = eng.update_streak("u1")
    assert p["streak_days"] == 5
    db.close()


# --- ORMMarketplaceEngine ---


def _marketplace_with_dev(db: Session) -> tuple:
    eng = ORMMarketplaceEngine(db=db)
    dev = eng.register_developer("u1", "Dev One")
    return eng, dev["developer_id"]


def test_marketplace_publish_plugin():
    db = _db()
    eng, dev_id = _marketplace_with_dev(db)
    p = eng.publish_plugin(dev_id, "Focus Boost", "boost focus", category="entrainment")
    assert p is not None
    assert p["name"] == "Focus Boost"
    assert p["status"] == "published"
    db.close()


def test_marketplace_list_plugins():
    db = _db()
    eng, dev_id = _marketplace_with_dev(db)
    eng.publish_plugin(dev_id, "A", "desc a", category="audio")
    eng.publish_plugin(dev_id, "B", "desc b", category="visual")
    all_plugins = eng.search_plugins()
    assert len(all_plugins) == 2
    audio_only = eng.search_plugins(category="audio")
    assert len(audio_only) == 1
    db.close()


def test_marketplace_install():
    db = _db()
    eng, dev_id = _marketplace_with_dev(db)
    p = eng.publish_plugin(dev_id, "X", "desc x")
    inst = eng.install_plugin(p["plugin_id"], "u1")
    assert inst["user_id"] == "u1"
    installs = eng.list_user_installs("u1")
    assert len(installs) == 1
    db.close()


def test_marketplace_review():
    db = _db()
    eng, dev_id = _marketplace_with_dev(db)
    p = eng.publish_plugin(dev_id, "Y", "desc y")
    r = eng.add_review(p["plugin_id"], "u1", 5, "Great plugin")
    assert r["rating"] == 5
    reviews = eng.list_reviews(p["plugin_id"])
    assert len(reviews) == 1
    db.close()


# --- ORMCollabEngine ---


def test_collab_create_channel():
    db = _db()
    eng = ORMCollabEngine(db=db)
    ch = eng.create_channel("general", creator_id="u1")
    assert ch["name"] == "general"
    assert "u1" in ch["members"]
    db.close()


def test_collab_get_channel():
    db = _db()
    eng = ORMCollabEngine(db=db)
    ch = eng.create_channel("random")
    loaded = eng.get_channel(ch["channel_id"])
    assert loaded is not None
    assert loaded["name"] == "random"
    db.close()


def test_collab_send_message():
    db = _db()
    eng = ORMCollabEngine(db=db)
    ch = eng.create_channel("test-ch")
    msg = eng.send_message(ch["channel_id"], "u1", "Hello world")
    assert msg["content"] == "Hello world"
    db.close()


def test_collab_get_messages():
    db = _db()
    eng = ORMCollabEngine(db=db)
    ch = eng.create_channel("chat")
    eng.send_message(ch["channel_id"], "u1", "msg1")
    eng.send_message(ch["channel_id"], "u2", "msg2")
    msgs = eng.get_messages(ch["channel_id"])
    assert len(msgs) == 2
    db.close()


def test_collab_join_channel():
    db = _db()
    eng = ORMCollabEngine(db=db)
    ch = eng.create_channel("private", creator_id="u1")
    result = eng.join_channel(ch["channel_id"], "u2")
    assert result is not None
    assert "u2" in result["members"]
    db.close()


def test_collab_join_nonexistent():
    db = _db()
    eng = ORMCollabEngine(db=db)
    assert eng.join_channel("fake", "u1") is None
    db.close()
