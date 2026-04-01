# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from fluctara.intelligence.coach import BrainCoach

def test_arcane_sapience_local_llm():
    coach = BrainCoach()
    session = coach.start_session("user_123")
    
    # Send a message with some simulated biometric context
    msg = coach.process_message(
        session.session_id, 
        text="I am feeling a bit distracted today.", 
        biometric_context="HRV: 35ms (Low), EVS: 42 (Poor)"
    )
    
    assert msg is not None
    assert msg.role == "coach"
    
    # If Rust engine is available, it should append the [Arcane Sapience] or [Fallback] tag
    # If not, it falls back to the old template logic.
    if getattr(coach, '_engine', None) is not None:
        assert "[Fallback]" in msg.text or "[Arcane Sapience]" in msg.text
        assert "HRV: 35ms" in msg.text
