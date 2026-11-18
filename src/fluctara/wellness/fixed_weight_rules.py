# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fixed-weight wellness rules
"""What the fixed-weight wellness scores are, and the refusal to score crisis risk.

The wellness "predictions" and burnout/relapse "risk" scores are weighted sums of the values a
client supplies, with weights chosen by hand. They are not fitted to any data, carry no
confidence, learn nothing, and are not clinical assessments; every response says so through
``method`` and ``basis``. Crisis risk is not scored at all: a number cannot tell anyone they are
safe, so a request for it is answered with crisis contacts instead.
"""

from __future__ import annotations

from typing import Any

from fluctara.wellness.crisis_support import crisis_support

METHOD = "fixed_weight_rule"
"""Name of the scoring method in every response."""

BASIS = (
    "Weighted sum of the values you supplied, with weights chosen by hand. Not fitted to any "
    "data, no confidence, nothing is learned, and not a clinical assessment or a forecast."
)
"""What a fixed-weight score is and is not."""

CRISIS_RISK_TYPE = "crisis"
"""The risk type that is never scored."""


class UnknownScoreTypeError(KeyError):
    """A prediction or risk type the fixed-weight rules do not define.

    A ``KeyError`` subclass, so existing lookups keep catching it; unlike a plain
    ``KeyError`` its text is the sentence itself, without the quotes ``KeyError``
    adds. Routes catch this class alone, so any other ``KeyError`` stays a
    programming error.
    """

    def __str__(self) -> str:
        """Return the sentence without ``KeyError`` quoting."""
        return str(self.args[0]) if self.args else "unknown score type"


def crisis_risk_refusal() -> dict[str, Any]:
    """Return the error detail for a crisis-risk request, with crisis contacts."""
    return {
        "error": "crisis_risk_not_scored",
        "message": (
            "Crisis risk is not scored. If you are thinking about harming yourself or feel "
            "unsafe, please contact one of the services below or your local emergency number."
        ),
        "crisis_support": crisis_support(),
    }
