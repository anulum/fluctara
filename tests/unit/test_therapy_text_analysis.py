# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy text analysis
"""Exercise therapy text analysis through the public interface."""

from __future__ import annotations

from fluctara.therapy.suite import (
    EmotionalAnalyzer,
)

# --- EmotionalAnalyzer ---


def test_analyzer_positive_text() -> None:
    """Positive words give a positive tone and valence."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel happy and grateful today")
    assert result["dominant_emotion"] == "positive"
    assert result["valence"] > 0
    assert result["crisis_indicated"] is False
    assert isinstance(result["distortions"], list)


def test_analyzer_negative_text() -> None:
    """Negative words give a negative tone and valence."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel sad and hopeless and worthless")
    assert result["dominant_emotion"] == "negative"
    assert result["valence"] < 0
    assert result["crisis_indicated"] is False


def test_analyzer_stressed_text() -> None:
    """Stress words give a stressed tone without a crisis."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I am so overwhelmed and stressed by everything")
    assert result["dominant_emotion"] == "stressed"
    assert result["arousal"] > 0


def test_analyzer_crisis_detection() -> None:
    """Self-harm language sets the crisis flag."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I want to end my life")
    assert result["crisis_indicated"] is True
    assert result["dominant_emotion"] == "crisis"


def test_analyzer_neutral_text() -> None:
    """Text without listed words is neutral."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("The weather is moderate today")
    assert result["dominant_emotion"] == "neutral"
    assert result["valence"] == 0.0


def test_analyzer_empty_text() -> None:
    """Empty text is neutral with zero valence and arousal."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("")
    assert result["dominant_emotion"] == "neutral"
    assert result["valence"] == 0.0
    assert result["arousal"] == 0.0
    assert result["crisis_indicated"] is False
    assert result["distortions"] == []


def test_analyzer_detects_cognitive_distortions() -> None:
    """A distortion cue phrase is reported."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I should always be perfect or nothing matters")
    assert len(result["distortions"]) > 0
