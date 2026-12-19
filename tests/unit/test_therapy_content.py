# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy content
"""Exercise therapy content through the public interface."""

from __future__ import annotations

from fluctara.therapy.suite import (
    ContentGenerator,
)

# --- ContentGenerator ---


def test_content_generate_affirmation_known_category() -> None:
    """A known category's affirmation is returned."""
    cg = ContentGenerator()
    result = cg.generate_affirmation("resilience")
    assert result["category"] == "resilience"
    assert isinstance(result["affirmation"], str)
    assert len(result["affirmation"]) > 0


def test_content_generate_affirmation_unknown_category_falls_back() -> None:
    """An unknown category falls back to self-worth."""
    cg = ContentGenerator()
    result = cg.generate_affirmation("nonexistent_category")
    assert result["category"] == "nonexistent_category"
    # Falls back to self_worth pool
    assert result["affirmation"] in [
        "I am enough exactly as I am.",
        "My value is not determined by my productivity.",
        "I deserve care and compassion.",
    ]


def test_content_generate_journaling_prompt() -> None:
    """A known category's journaling prompt is returned."""
    cg = ContentGenerator()
    result = cg.generate_journaling_prompt("self_compassion")
    assert result["category"] == "self_compassion"
    assert isinstance(result["prompt"], str)


def test_content_generate_journaling_prompt_unknown_falls_back() -> None:
    """An unknown category falls back to gratitude."""
    cg = ContentGenerator()
    result = cg.generate_journaling_prompt("unknown")
    assert result["category"] == "unknown"
    # Falls back to gratitude pool
    assert result["prompt"] in [
        "List three small things that went well today.",
        "Who helped you this week and how?",
        "What does your body allow you to do that you appreciate?",
    ]


def test_content_generate_meditation_script_known_theme() -> None:
    """A known theme's script embeds the duration."""
    cg = ContentGenerator()
    result = cg.generate_meditation_script("body_scan", 15)
    assert result["theme"] == "body_scan"
    assert result["duration_minutes"] == 15
    assert "15" in result["script"]


def test_content_generate_meditation_script_unknown_theme_falls_back() -> None:
    """An unknown theme falls back to breath."""
    cg = ContentGenerator()
    result = cg.generate_meditation_script("ocean_waves", 10)
    assert result["theme"] == "ocean_waves"
    # Falls back to breath script
    assert "breath" in result["script"].lower()


def test_content_generate_cognitive_reframe_known_distortions() -> None:
    """Known distortions get their reframe prompts."""
    cg = ContentGenerator()
    result = cg.generate_cognitive_reframe(
        "I'm a total failure",
        ["all_or_nothing", "catastrophizing"],
    )
    assert result["original_thought"] == "I'm a total failure"
    assert len(result["reframe_prompts"]) == 2
    assert "middle-ground" in result["reframe_prompts"][0]


def test_content_generate_cognitive_reframe_no_distortions() -> None:
    """Without distortions a general prompt is returned."""
    cg = ContentGenerator()
    result = cg.generate_cognitive_reframe("Something happened", [])
    assert result["distortions"] == []
    assert len(result["reframe_prompts"]) == 1
    assert "alternative" in result["reframe_prompts"][0].lower()
