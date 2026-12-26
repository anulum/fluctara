# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shell of the purchase pages
"""The page frame and the form reader that every purchase page without an account shares."""

from __future__ import annotations

from html import escape
from urllib.parse import parse_qs

from fastapi import Request
from fastapi.responses import HTMLResponse

RECOVERY_PATH = "/api/v1/public-purchases/recover"
WITHDRAWAL_PATH = "/api/v1/public-purchases/withdraw"
_FORM_TYPE = "application/x-www-form-urlencoded"


class FormRefused(Exception):
    """A submitted form cannot be read; ``message`` is meant for the person at the form."""

    def __init__(self, message: str, status_code: int) -> None:
        """Keep the sentence for the page and the HTTP status of the answer."""
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def page(title: str, content: str, *, status_code: int = 200) -> HTMLResponse:
    """Wrap escaped ``content`` in the page of the purchase journey.

    Parameters
    ----------
    title : str
        Plain title; it is escaped here.
    content : str
        HTML whose variable parts the caller has escaped.
    status_code : int
        HTTP status of the answer.

    Returns
    -------
    HTMLResponse
        A page that no cache keeps, no search engine lists and that sends no referrer.
    """
    body = f"""<!doctype html>
<html lang="en-GB"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive">
<title>{escape(title)} — Fluctara</title>
<style>
:root{{color-scheme:dark;background:#071014;color:#eaf7f6;font:16px/1.55 system-ui,sans-serif}}
body{{margin:0}}main{{max-width:48rem;margin:0 auto;padding:clamp(2rem,7vw,6rem) 1.25rem}}
a{{color:#63d9d1}}
.card{{background:#0d1a1f;border:1px solid #284149;border-radius:1rem;padding:1.25rem}}
.asset{{display:flex;align-items:center;justify-content:space-between;gap:1rem;
border-top:1px solid #284149;padding:1rem 0}}
button{{background:#63d9d1;color:#041012;border:0;border-radius:2rem;
padding:.7rem 1rem;font-weight:700;cursor:pointer}}
input{{box-sizing:border-box;display:block;width:100%;max-width:30rem;min-height:44px;
padding:.65rem;margin:.5rem 0 1rem;background:#071014;color:inherit;border:1px solid #a8c3c2;
border-radius:.4rem;font:inherit}}:focus-visible{{outline:3px solid #63d9d1;outline-offset:4px}}
small{{color:#a8c3c2}}h1{{font-size:clamp(2rem,7vw,4rem);line-height:1.05}}
</style></head><body><main><p><a href="https://fluctara.com/">FLUCTARA</a></p>{content}
<p><a href="{RECOVERY_PATH}">My purchases — recover access</a><br>
<a href="{WITHDRAWAL_PATH}">Withdraw from contract here</a></p>
<p><small>Need help? <a href="mailto:support@fluctara.com">support@fluctara.com</a></small></p>
</main></body></html>"""
    return HTMLResponse(
        body,
        status_code=status_code,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow, noarchive",
        },
    )


def _from_this_page(request: Request) -> bool:
    """Return whether a browser sent the form from a page of this server."""
    origin = request.headers.get("origin")
    # Our no-referrer policy can produce an opaque Origin on browser form POSTs.
    same_origin_opaque = origin == "null" and request.headers.get("sec-fetch-site") == "same-origin"
    return origin in {None, str(request.base_url).rstrip("/")} or same_origin_opaque


async def read_form(
    request: Request, fields: frozenset[str], *, limit: int = 4096
) -> dict[str, str]:
    """Read a URL-encoded form that holds each of ``fields`` exactly once.

    Parameters
    ----------
    request : Request
        The form request; its body is read here and nowhere else.
    fields : frozenset[str]
        Names of the fields, no more and no fewer.
    limit : int
        Largest accepted body in bytes.

    Returns
    -------
    dict[str, str]
        The text of every field as it was typed.

    Raises
    ------
    FormRefused
        Another encoding, another origin, a body over the limit, or other fields.
    """
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != _FORM_TYPE:
        raise FormRefused("Please submit the form below.", 415)
    if not _from_this_page(request):
        raise FormRefused("Please submit the form from this page.", 403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise FormRefused("The submitted form is too large.", 413)
    try:
        values = parse_qs(
            body.decode("utf-8"),
            strict_parsing=True,
            keep_blank_values=True,
            max_num_fields=len(fields) + 1,
        )
    except ValueError as exc:
        raise FormRefused("The submitted form could not be read.", 400) from exc
    if set(values) != fields or any(len(found) != 1 for found in values.values()):
        raise FormRefused("The submitted form could not be read.", 400)
    return {name: found[0] for name, found in values.items()}
