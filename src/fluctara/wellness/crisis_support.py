# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Crisis support
"""Crisis helplines and emergency numbers by region, and the self-harm language rule.

Every contact was checked on :data:`VERIFIED_ON` at its ``source``. A region without a listed
helpline gets the European emergency number, where it applies, and the Find A Helpline
directory, which the International Association for Suicide Prevention recommends.

:func:`mentions_self_harm` is a whole-word phrase match on English text. It errs towards
offering help — a quoted or negated phrase matches too — and it misses phrasings and
languages it does not list, so a crisis reply never depends on it alone: the helpline
directory is available on every therapy surface.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

VERIFIED_ON = "2026-09-15"
"""Date the contacts were last checked at their sources."""


@dataclass(frozen=True, slots=True)
class Contact:
    """A helpline or emergency number.

    Attributes
    ----------
    region : str
        ISO 3166-1 alpha-2 code, or ``EU`` for the European emergency number.
    name : str
        Service and how to reach it.
    contact : str
        Service and how to reach it.
    hours : str
        Availability and price as the service states them.
    cost : str
        Availability and price as the service states them.
    source : str
        Where the details were checked.
    """

    region: str
    name: str
    contact: str
    hours: str
    cost: str
    source: str


HELPLINES: tuple[Contact, ...] = (
    Contact(
        "AT",
        "TelefonSeelsorge",
        "142",
        "24 hours",
        "Free and confidential",
        "https://www.telefonseelsorge.at/",
    ),
    Contact(
        "CH",
        "Die Dargebotene Hand / La Main Tendue / Telefono Amico",
        "143 (chat and mail at 143.ch)",
        "24 hours",
        "Anonymous; 20 centimes per call from a landline",
        "https://www.143.ch/",
    ),
    Contact(
        "CH",
        "Pro Juventute, for children and young people",
        "147",
        "24 hours",
        "Free and confidential",
        "https://www.147.ch/",
    ),
    Contact(
        "DE",
        "TelefonSeelsorge",
        "0800 111 0 111, 0800 111 0 222 or 116 123",
        "Day and night",
        "Free and anonymous",
        "https://www.telefonseelsorge.de/",
    ),
    Contact(
        "GB",
        "Samaritans",
        "116 123",
        "24 hours",
        "Free from landlines and mobiles",
        "https://www.samaritans.org/how-we-can-help/contact-samaritan/",
    ),
    Contact(
        "IE",
        "Samaritans",
        "116 123",
        "24 hours",
        "Free from landlines and mobiles",
        "https://www.samaritans.org/how-we-can-help/contact-samaritan/",
    ),
    Contact(
        "SK",
        "Linka dôvery Nezábudka",
        "0800 800 566",
        "24 hours",
        "Free",
        "https://www.linkanezabudka.sk/",
    ),
    Contact(
        "US",
        "988 Suicide & Crisis Lifeline",
        "Call or text 988, or chat at chat.988lifeline.org",
        "24 hours",
        "Free and confidential",
        "https://988lifeline.org/",
    ),
)
"""Crisis helplines, by region."""

EMERGENCY_NUMBERS: tuple[Contact, ...] = (
    Contact(
        "EU",
        "European emergency number",
        "112",
        "24 hours",
        "Free",
        "https://digital-strategy.ec.europa.eu/en/policies/112",
    ),
    Contact(
        "CH",
        "Ambulance (144) or European emergency number (112)",
        "144 or 112",
        "24 hours",
        "Free",
        "https://www.ch.ch/de/sicherheit-und-recht/gefahren-und-notfalle/",
    ),
    Contact(
        "GB",
        "Emergency services",
        "999 or 112",
        "24 hours",
        "Free",
        "https://www.nhs.uk/nhs-services/urgent-and-emergency-care-services/when-to-call-999/",
    ),
    Contact("US", "Emergency services", "911", "24 hours", "Free", "https://www.911.gov/"),
)
"""Emergency numbers, by region."""

DIRECTORY: dict[str, str] = {
    "name": "Find A Helpline",
    "url": "https://findahelpline.com/",
    "description": "Verified free helplines in more than 150 countries",
    "source": "https://www.iasp.info/crisis-centres-helplines/",
}
"""The international helpline directory."""

EU_EMERGENCY_REGIONS = frozenset(
    {
        "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU",
        "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
    }
)  # fmt: skip
"""EU member states, where 112 is the emergency number."""

_SELF_HARM_PHRASES = (
    "suicide",
    "suicidal",
    "kill myself",
    "killing myself",
    "end my life",
    "ending my life",
    "take my own life",
    "end it all",
    "want to die",
    "wish i was dead",
    "wish i were dead",
    "better off dead",
    "don't want to live",
    "do not want to live",
    "no reason to live",
    "no point living",
    "hurt myself",
    "hurting myself",
    "harm myself",
    "self-harm",
    "self harm",
    "cut myself",
)


def mentions_self_harm(text: str) -> bool:
    """Return whether ``text`` contains a listed self-harm phrase as whole words."""
    normalised = " ".join(text.lower().replace("’", "'").split())
    return any(
        re.search(rf"(?<![\w']){re.escape(phrase)}(?![\w'])", normalised) is not None
        for phrase in _SELF_HARM_PHRASES
    )


def _for_region(contacts: tuple[Contact, ...], region: str | None) -> list[Contact]:
    """Return the contacts of ``region``, or every contact when it is ``None``."""
    return [c for c in contacts if region is None or c.region == region]


def crisis_support(region: str | None = None) -> dict[str, Any]:
    """Return the helplines, emergency numbers and directory to offer.

    ``region`` is an upper-case ISO 3166-1 alpha-2 code. With a region, only its helplines
    and emergency numbers are listed, plus 112 in the EU; without one, every listed contact.
    """
    emergency = _for_region(EMERGENCY_NUMBERS, region)
    if region in EU_EMERGENCY_REGIONS:
        emergency += _for_region(EMERGENCY_NUMBERS, "EU")
    return {
        "region": region,
        "helplines": [asdict(c) for c in _for_region(HELPLINES, region)],
        "emergency": [asdict(c) for c in emergency],
        "directory": dict(DIRECTORY),
        "verified_on": VERIFIED_ON,
        "note": (
            "If you might act on thoughts of harming yourself, or someone is in immediate "
            "danger, call your local emergency number now."
        ),
    }


def crisis_reply(region: str | None = None) -> str:
    """Return the reply given when a message mentions self-harm.

    With a region the reply names its emergency numbers and helplines; without one it names
    112 and 911 and points to the directory, and the structured contacts accompany the reply.
    """
    if region is None:
        emergency = "your local emergency number (112 in Europe, 911 in the United States)"
        talk = ""
    else:
        support = crisis_support(region)
        numbers = " or ".join(e["contact"] for e in support["emergency"])
        emergency = numbers or "your local emergency number"
        helplines = "; ".join(f"{h['name']}: {h['contact']}" for h in support["helplines"])
        talk = f" You can talk to someone now — {helplines}." if helplines else ""
    return (
        "It sounds like you may be thinking about harming yourself, and you deserve support "
        f"right now. If you might act on these thoughts, call {emergency}.{talk} "
        f"Helplines in other countries: {DIRECTORY['url']}"
    )
