# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Content Gen

from __future__ import annotations

from typing import Any

from fluctara.intelligence.content_gen import ContentGenerator


def _gen() -> Any:
    return ContentGenerator()


def test_describe_known_protocol() -> None:
    c = _gen().describe_protocol("deep_sleep")
    assert "delta" in c.text.lower() or "sleep" in c.text.lower()


def test_describe_unknown_protocol() -> None:
    c = _gen().describe_protocol("custom_xyz")
    assert "custom_xyz" in c.text


def test_tips_for_sleep() -> None:
    c = _gen().tips_for_intent("sleep")
    assert "dim" in c.text.lower() or "screen" in c.text.lower()


def test_tips_for_unknown() -> None:
    c = _gen().tips_for_intent("unknown")
    assert len(c.text) > 0


def test_progress_narrative_good() -> None:
    c = _gen().progress_narrative(20, 75.0, "A", "improving")
    assert "20 sessions" in c.text
    assert "strong" in c.text.lower()
    assert "upward" in c.text.lower()


def test_progress_narrative_poor() -> None:
    c = _gen().progress_narrative(3, 35.0, "D", "declining")
    assert "improvement" in c.text.lower()
    assert "dipped" in c.text.lower()


def test_progress_narrative_single() -> None:
    c = _gen().progress_narrative(1, 60.0, "C", "stable")
    assert "1 session" in c.text
