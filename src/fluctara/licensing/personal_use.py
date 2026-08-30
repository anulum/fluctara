# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal use licence for delivered media
"""What a buyer may do with a delivered file, and what makes that enforceable.

A downloaded WAV cannot be technically prevented from being uploaded anywhere.
Nothing in this module pretends otherwise. What it does is make the permission
exact, versioned, and carried inside the file, so that three separate things
become possible: the buyer knows the boundary before paying, the file states it
years later to whoever holds it, and a copy that turns up in public can be
attributed to the order it was issued for.

**The version string is bound to the text.** ``licence_digest`` hashes the
clauses themselves, so editing a clause without moving the version is a change
the release gate can see. A version that names terms nobody can reconstruct is
not a licence, it is a label.

**The copy reference must not be personal data.** If a buyer uploads the file,
its tags become public with it. An email address or a name in those tags would
be a disclosure we caused, not one they chose, so ``CopyMark`` accepts only a
token in a fixed opaque shape and refuses an address, a name carrying a space,
or a domain outright. It maps back to the order in our own records and nowhere
else.

**Identifying a copy costs deduplication.** Delivered files are addressed by
digest, and two buyers who configure the same session share one render because
of it. A per-copy reference makes every copy a different file by construction.
The reference is therefore optional here rather than assumed: a shared master
carries the licence and no reference, an individually marked copy carries both,
and which one is issued is a decision made outside this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fluctara.canonical import canonical_digest

#: Authored with the terms, never taken from the clock. Moving the text without
#: moving this is what ``licence_digest`` exists to catch.
LICENCE_VERSION = "2026-08-29"

LICENCE_NAME = "Fluctara Personal Use Licence"

#: The durable address of the full text. Written into every delivered file,
#: because a file outlives the page it was bought from.
LICENCE_URL = "https://fluctara.com/licence/"

#: Where a use outside the grant is arranged. Naming it inside the file keeps a
#: prohibited use from being the only route a listener can see.
LICENCE_CONTACT = "protoscience@anulum.li"

#: What the buyer may do. Stated first, and deliberately wider than the minimum:
#: a licence read only as a list of refusals invites the reader to test it.
PERMITTED: tuple[str, ...] = (
    "Listen to or watch the file yourself, as often as you like, for as long as you keep it.",
    "Keep it on any device you own, and move it between them.",
    "Convert it to another format for your own playback.",
    "Play it where you are, to people who are there with you, outside any business setting.",
    "Keep your copy after the download window closes.",
)

#: What the grant does not cover. Each clause names a thing a person actually
#: does, rather than a legal category, because the reader is a buyer.
PROHIBITED: tuple[str, ...] = (
    "Uploading it to any public or shared service, including video, music, social and "
    "file-sharing platforms.",
    "Passing it on — sending, selling, lending, or sharing the file or any part of it, "
    "including an excerpt.",
    "Broadcasting or streaming it, or playing it in any public or commercial place.",
    "Using it in a paid or professional practice, in a venue, or as part of a service "
    "offered to others.",
    "Including it in another work, product, or dataset, or using it to train a model.",
    "Removing or altering the identifying information carried inside the file.",
)

#: The consequence, stated once. Kept out of ``PROHIBITED`` because it is not a
#: prohibited act but what follows from one.
TERMINATION = (
    "The permission above ends if the file is used outside it. Ending it does not require "
    "notice and does not entitle anyone to a refund of a completed purchase."
)

#: The route out of the grant, rather than around it.
SEPARATE_LICENCE = (
    "Practice, venue, broadcast and commercial use are available under a separate licence. "
    f"Ask at {LICENCE_CONTACT} rather than assuming the answer is no."
)

#: What a buyer keeps regardless. A licence that overstated its reach would be
#: both wrong and unenforceable, so the limits of the claim are stated in it.
RESERVATIONS = (
    "This licence covers the recording delivered to you. It does not claim the frequencies, "
    "the method, or the idea of a binaural session, none of which anybody owns."
)

_OPAQUE_REFERENCE = re.compile(r"^[A-Z]{2,6}-[0-9A-HJ-NP-Z]{8,32}$")
_LOOKS_PERSONAL = re.compile(r"[@\s]|\.[a-z]{2,}$", re.IGNORECASE)


class LicenceError(ValueError):
    """A licence marking that would misstate the grant or disclose the buyer."""


def licence_digest() -> str:
    """Return the digest binding :data:`LICENCE_VERSION` to the exact clauses.

    Computed over the terms rather than authored beside them, so a clause that
    is edited in place moves the digest and a published licence stops matching
    the one the files were delivered under.
    """

    return canonical_digest(
        {
            "name": LICENCE_NAME,
            "version": LICENCE_VERSION,
            "url": LICENCE_URL,
            "permitted": list(PERMITTED),
            "prohibited": list(PROHIBITED),
            "termination": TERMINATION,
            "separate_licence": SEPARATE_LICENCE,
            "reservations": RESERVATIONS,
        }
    )


def short_notice() -> str:
    """Return the one-line grant written into the copyright field of every file.

    Short because it has to survive a tag field with a practical length limit,
    and it names the address of the full text rather than summarising it away.
    """

    return (
        f"{LICENCE_NAME} {LICENCE_VERSION}. Personal use only — no redistribution, "
        f"public upload, broadcast or commercial use. {LICENCE_URL}"
    )


@dataclass(frozen=True)
class CopyMark:
    """An opaque reference identifying one delivered copy.

    Held separately from the licence because a licence is the same for everyone
    and a copy reference is the one thing that is not.

    **Available and not in use, decided on 2026-08-30.** Stamping every delivered
    file would let a leaked copy be traced back to an order, and would end
    deduplication to do it: two buyers of the same programme receive the same
    bytes under the same digest today, and custody stores that once. Marking
    makes every sale its own object for ever. With nothing sold yet that spends a
    property we have on forensics for a leak that has not happened, so
    :class:`~fluctara.audio.tagging.SessionTags` leaves ``copy`` unset and this
    class waits for the day the trade is worth making.
    """

    #: Opaque order-scoped token, of the form ``FLX-XXXXXXXX``. Maps to an order
    #: only in our own records, so a file that is uploaded publicly identifies
    #: the copy without exposing the person who bought it.
    reference: str

    def __post_init__(self) -> None:
        """Refuse a reference that is not opaque, and one that discloses a buyer."""

        if not isinstance(self.reference, str) or not self.reference:
            raise LicenceError("copy reference must be a non-empty string")
        if _LOOKS_PERSONAL.search(self.reference):
            raise LicenceError(
                "copy reference must be opaque: an address, a name or a domain would be "
                "published with the file if it were uploaded"
            )
        if not _OPAQUE_REFERENCE.match(self.reference):
            raise LicenceError(
                "copy reference must look like FLX-XXXXXXXX, using digits and upper-case "
                "letters excluding I, O and the letter L"
            )

    @property
    def notice(self) -> str:
        """Return the sentence naming this copy, for the file's own tags."""

        return f"Issued as copy {self.reference}. This copy is individually identified."


__all__ = [
    "LICENCE_CONTACT",
    "LICENCE_NAME",
    "LICENCE_URL",
    "LICENCE_VERSION",
    "PERMITTED",
    "PROHIBITED",
    "RESERVATIONS",
    "SEPARATE_LICENCE",
    "TERMINATION",
    "CopyMark",
    "LicenceError",
    "licence_digest",
    "short_notice",
]
