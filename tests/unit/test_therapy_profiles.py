# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy profiles and mood histories
"""Exercise therapy profiles and mood histories through the public interface."""

from __future__ import annotations

from fluctara.therapy.suite import (
    TherapyFramework,
    TherapySuite,
)


def test_engine_get_mood_summary_stale_entries_only() -> None:
    # A profile that exists but whose only mood entry falls outside the window
    # returns the empty summary (the "no recent entries" branch).
    """Entries older than the period give an empty summary."""
    eng = TherapySuite()
    eng.log_mood("u1", score=6, energy=6, anxiety=3, sleep_hours=7.0)
    # Backdate the stored entry through the store (memory mode returns the
    # live mapping) so the only entry falls outside the 7-day window.
    profile = eng._load("profile", "u1")
    assert profile is not None
    profile["mood_entries"][0]["timestamp"] = "2000-01-01T00:00:00+00:00"
    summary = eng.get_mood_summary("u1", days=7)
    assert summary["entries"] == 0


def test_engine_get_profile_creates_default() -> None:
    """Reading a profile creates the empty one."""
    eng = TherapySuite()
    profile = eng.get_profile("new_user")
    assert profile["user_id"] == "new_user"
    assert profile["preferred_framework"] == TherapyFramework.CBT
    assert profile["session_count"] == 0


def test_engine_update_profile() -> None:
    """Known profile fields are replaced."""
    eng = TherapySuite()
    eng.get_profile("u1")
    updated = eng.update_profile(
        "u1",
        {
            "preferred_framework": TherapyFramework.ACT,
            "goals": ["reduce anxiety", "improve sleep"],
        },
    )
    assert updated["preferred_framework"] == TherapyFramework.ACT
    assert updated["goals"] == ["reduce anxiety", "improve sleep"]


def test_engine_update_profile_ignores_unknown_fields() -> None:
    """Unknown profile fields are ignored."""
    eng = TherapySuite()
    updated = eng.update_profile("u1", {"nonexistent_field": "value"})
    assert "nonexistent_field" not in updated


def test_engine_log_mood_and_retrieve() -> None:
    """A logged mood entry is read back."""
    eng = TherapySuite()
    entry = eng.log_mood("u1", score=8, energy=7, anxiety=2, sleep_hours=7.5)
    assert entry["score"] == 8
    assert entry["energy"] == 7
    assert entry["anxiety"] == 2
    assert entry["sleep_hours"] == 7.5
    entries = eng.get_mood_entries("u1")
    assert len(entries) == 1
    assert entries[0]["score"] == 8


def test_engine_log_mood_clamps_values() -> None:
    """Mood scores are clamped to 1-10."""
    eng = TherapySuite()
    entry = eng.log_mood("u1", score=99, energy=0, anxiety=-5, sleep_hours=6.0)
    assert entry["score"] == 10
    assert entry["energy"] == 1
    assert entry["anxiety"] == 1


def test_engine_get_mood_entries_empty() -> None:
    """An account without a profile has no mood entries."""
    eng = TherapySuite()
    entries = eng.get_mood_entries("no_such_user")
    assert entries == []


def test_engine_get_mood_entries_limit() -> None:
    """Only the latest entries up to the limit are returned."""
    eng = TherapySuite()
    for i in range(10):
        eng.log_mood("u1", score=i + 1, energy=5, anxiety=5, sleep_hours=7.0)
    entries = eng.get_mood_entries("u1", limit=3)
    assert len(entries) == 3
    # Should return the last 3 entries
    assert entries[0]["score"] == 8
    assert entries[2]["score"] == 10


def test_engine_get_mood_summary() -> None:
    """The summary averages recent entries."""
    eng = TherapySuite()
    eng.log_mood("u1", score=6, energy=5, anxiety=4, sleep_hours=7.0)
    eng.log_mood("u1", score=8, energy=7, anxiety=2, sleep_hours=8.0)
    summary = eng.get_mood_summary("u1", days=7)
    assert summary["entries"] == 2
    assert summary["avg_score"] == 7.0
    assert summary["avg_energy"] == 6.0
    assert summary["avg_anxiety"] == 3.0
    assert summary["avg_sleep_hours"] == 7.5


def test_engine_get_mood_summary_no_user() -> None:
    """An account without a profile has an empty summary."""
    eng = TherapySuite()
    summary = eng.get_mood_summary("ghost_user", days=7)
    assert summary["entries"] == 0
    assert "avg_score" not in summary
