# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Distortion cues
"""Phrase cues that suggest a cognitive distortion, matched as whole words.

A match is a prompt for reflection, not a finding: "never" in "I never skip breakfast" is
matched too. Phrases are English; other languages match nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

DISTORTION_CUES: dict[str, tuple[str, ...]] = {
    "all_or_nothing": (
        "always",
        "never",
        "everyone",
        "no one",
        "nobody",
        "nothing",
        "everything",
        "total failure",
        "completely useless",
    ),
    "catastrophizing": (
        "disaster",
        "ruined",
        "the worst",
        "can't handle",
        "cannot handle",
        "is over",
        "will never recover",
    ),
    "mind_reading": (
        "they think",
        "he thinks",
        "she thinks",
        "must think",
        "must hate me",
        "hates me",
        "they all think",
    ),
    "should_statements": ("should", "shouldn't", "should not", "ought to", "must always"),
    "emotional_reasoning": (
        "i feel stupid",
        "i feel useless",
        "i feel like a failure",
        "feel it so it must be",
        "therefore i am",
    ),
    "personalization": ("my fault", "because of me", "i caused", "i ruined", "blame myself"),
}
"""Cue phrases per distortion, lower case."""


def _normalise(text: str) -> str:
    """Lower-case ``text``, straighten apostrophes and collapse whitespace."""
    return " ".join(text.lower().replace("’", "'").split())


def matches_cue(text: str, cues: Iterable[str]) -> bool:
    """Return whether any cue occurs in ``text`` as whole words."""
    normalised = _normalise(text)
    return any(
        re.search(rf"(?<![\w']){re.escape(cue)}(?![\w'])", normalised) is not None for cue in cues
    )


def possible_distortions(text: str) -> list[str]:
    """Return the distortions whose cues occur in ``text``, in catalogue order."""
    return [name for name, cues in DISTORTION_CUES.items() if matches_cue(text, cues)]
