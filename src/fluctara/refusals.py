# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller-facing validation messages
"""Keep authored validation messages separate from library diagnostics."""


class RequestRefusal(ValueError):
    """A validation rule with a message written for the caller."""

    def __init__(self, detail: str) -> None:
        """Record the published sentence independently of exception formatting."""
        super().__init__(detail)
        self.detail = detail


def refusal_detail(error: ValueError, fallback: str) -> str:
    """Return only an authored refusal or the operation's fixed failure message.

    Parameters
    ----------
    error : ValueError
        Failure raised while processing a request.
    fallback : str
        Caller-facing text for any unexpected validation failure.

    Returns
    -------
    str
        The published message without interpreter or library diagnostics.
    """
    return error.detail if isinstance(error, RequestRefusal) else fallback
