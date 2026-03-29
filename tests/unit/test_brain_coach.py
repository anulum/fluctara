# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Brain Coach

from __future__ import annotations

from fluctara.intelligence.coach import BrainCoach, CoachingStyle


def test_start_session():
    coach = BrainCoach()
    session = coach.start_session("u1", CoachingStyle.SUPPORTIVE)
    assert len(session.messages) == 1
    assert session.messages[0].role == "coach"
    assert "feeling" in session.messages[0].text.lower()


def test_process_message_tired():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "I'm so tired today")
    assert msg is not None
    assert "sleep" in msg.text.lower() or "rest" in msg.text.lower()


def test_process_message_anxious():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "Feeling really anxious")
    assert "calm" in msg.text.lower() or "breathing" in msg.text.lower()


def test_process_message_focus():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "Need to focus on work")
    assert "focus" in msg.text.lower()


def test_process_message_generic():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "Hello")
    assert msg is not None


def test_debrief_good_session():
    coach = BrainCoach()
    debrief = coach.generate_debrief("s1", 78.0, 92.0, "A", 30.0, "deep_focus")
    assert "A" in debrief.evs_summary
    assert len(debrief.strengths) >= 2


def test_debrief_poor_session():
    coach = BrainCoach()
    debrief = coach.generate_debrief("s1", 35.0, 45.0, "D", 10.0, "instant_calm")
    assert len(debrief.improvements) >= 2


def test_different_styles():
    coach = BrainCoach()
    for style in CoachingStyle:
        session = coach.start_session("u1", style)
        assert len(session.messages) == 1


def test_conversation_history():
    coach = BrainCoach()
    session = coach.start_session("u1")
    coach.process_message(session.session_id, "Hi")
    coach.process_message(session.session_id, "I want to relax")
    s = coach.get_session(session.session_id)
    assert len(s.messages) == 5  # greeting + 2 user + 2 coach
