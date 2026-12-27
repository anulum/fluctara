# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal pages
"""The form by which a consumer withdraws from a contract without an account."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.commerce_unavailable import commerce_token_key
from fluctara.api.v1.purchase_access import MerchantId
from fluctara.api.v1.purchase_page_shell import WITHDRAWAL_PATH, FormRefused, page, read_form
from fluctara.commerce.purchase_custody import PurchaseCustody
from fluctara.commerce.withdrawal import WithdrawalService, spoken_time
from fluctara.contracts.withdrawal import WithdrawalReceipt, WithdrawalStatement
from fluctara.db.deps import Session, get_db
from fluctara.mail.bootstrap import support_address
from fluctara.mail.provider import get_mail_service, get_mail_store

router = APIRouter(prefix="/api/v1/public-purchases", tags=["public-purchase-pages"])

#: Three fields of text that may be fully percent-encoded.
_FORM_LIMIT = 16_384
_FIELD_HELP = {
    "name": "Enter your name, at most 200 characters.",
    "contract": "Say which purchase or membership it is, in at most 300 characters.",
    "email": "Enter a valid email address.",
}


def _withdrawals(db: Session = Depends(get_db)) -> WithdrawalService:
    """Assemble the service; a missing commerce key is a caller-safe 503."""
    return WithdrawalService(
        db,
        custody=PurchaseCustody(commerce_token_key(surface="withdrawal")),
        mail_store=get_mail_store(),
        mail_service=get_mail_service(),
    )


Withdrawals = Annotated[WithdrawalService, Depends(_withdrawals)]


def _by_mail() -> str:
    """Name the way that is always open and counts the same."""
    address = escape(support_address(), quote=True)
    return (
        f'An email to <a href="mailto:{address}">{address}</a> with your name and the contract '
        "counts just the same."
    )


def _form(
    values: Mapping[str, str] | None = None, error: str = "", *, status_code: int = 200
) -> HTMLResponse:
    """Render the form with what was typed before, and the reason why it came back."""
    typed = {name: escape((values or {}).get(name, ""), quote=True) for name in _FIELD_HELP}
    message = f'<p role="alert">{escape(error)}</p>' if error else ""
    return page(
        "Withdraw from contract",
        "<h1>Withdraw from contract</h1><p>Use this form to withdraw from a purchase or a "
        "membership. You do not need to give a reason. The right lasts fourteen days. For a "
        "programme file it ends earlier, with the first download: see your "
        '<a href="https://fluctara.com/statutory-rights/">statutory rights</a>.</p>'
        f'{message}<form method="post" action="{WITHDRAWAL_PATH}" class="card">'
        '<label for="withdrawal-name">Your name</label>'
        '<input id="withdrawal-name" name="name" autocomplete="name" maxlength="200" required '
        f'value="{typed["name"]}">'
        '<label for="withdrawal-contract">The contract you withdraw from</label>'
        '<input id="withdrawal-contract" name="contract" maxlength="300" required '
        f'aria-describedby="contract-help" value="{typed["contract"]}">'
        '<p id="contract-help"><small>For example the name of the programme, the number on your '
        "receipt, or “Premium membership”.</small></p>"
        '<label for="withdrawal-email">Email address for the confirmation</label>'
        '<input id="withdrawal-email" name="email" type="email" autocomplete="email" '
        'inputmode="email" maxlength="320" required aria-describedby="email-help" '
        f'value="{typed["email"]}">'
        '<p id="email-help"><small>Use the address of the purchase if you still can. We keep '
        "your statement encrypted as proof for both sides.</small></p>"
        '<button type="submit">Confirm withdrawal</button></form>'
        f"<p>{_by_mail()}</p>",
        status_code=status_code,
    )


def _received(receipt: WithdrawalReceipt) -> HTMLResponse:
    """Show the number and the time of a stored statement, and how it gets confirmed."""
    confirmation = (
        "We send a confirmation with the content of your statement to the address you gave."
        if receipt.confirmed_by_mail
        else "This address already got several confirmations today, so we confirm this statement "
        "by hand. Keep its number."
    )
    return page(
        "Withdrawal received",
        '<h1>We received your withdrawal</h1><div class="card" role="status">'
        f"<p>Statement number <strong>{escape(receipt.statement_id)}</strong><br>"
        f"Received {escape(spoken_time(receipt.received_at))}</p>"
        f"<p>{confirmation} "
        "We check the statement and write to you about the result. If the withdrawal is valid, "
        "you get your money back within fourteen days.</p></div>",
    )


def withdrawal_unavailable(*, status_code: int = 503) -> HTMLResponse:
    """Say that the form does not work now, and how to withdraw all the same."""
    return page(
        "Withdrawal form unavailable",
        "<h1>The withdrawal form does not work right now</h1>"
        f'<p role="alert">Your statement was not confirmed here. {_by_mail()} You can also '
        "send the form again later.</p>",
        status_code=status_code,
    )


@router.get("/withdraw", response_model=None, include_in_schema=False)
def withdrawal_page() -> HTMLResponse:
    """Offer the form at any time, also while the shop itself is closed."""
    return _form()


@router.post("/withdraw", response_model=None, include_in_schema=False)
async def submit_withdrawal(
    request: Request, merchant_id: MerchantId, withdrawals: Withdrawals
) -> HTMLResponse:
    """Store one statement and confirm it on the page and by mail.

    Parameters
    ----------
    request : Request
        URL-encoded form with the name, the contract and the address.
    merchant_id : MerchantId
        Server-owned merchant scope.
    withdrawals : Withdrawals
        Sealed statements and the mail queue.

    Returns
    -------
    HTMLResponse
        The number and time of the statement, or the form with what has to change.
    """
    try:
        fields = await read_form(request, frozenset(_FIELD_HELP), limit=_FORM_LIMIT)
    except FormRefused as exc:
        return _form(error=exc.message, status_code=exc.status_code)
    try:
        statement = WithdrawalStatement(**fields)
    except ValidationError as exc:
        wrong = {str(error["loc"][0]) for error in exc.errors()}
        help_text = " ".join(text for name, text in _FIELD_HELP.items() if name in wrong)
        return _form(fields, help_text, status_code=400)
    try:
        receipt = await run_in_threadpool(withdrawals.declare, merchant_id, statement)
    except SQLAlchemyError, sqlite3.Error:
        return withdrawal_unavailable()
    return _received(receipt)
