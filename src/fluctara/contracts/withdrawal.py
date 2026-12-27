# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal from a contract
"""What a consumer states to withdraw from a contract, and what is confirmed to them."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, field_validator

from fluctara.contracts.purchase_access import PurchaseModel, PurchaseRecoveryRequest


class WithdrawalStatement(PurchaseRecoveryRequest):
    """The three facts of a statement: who withdraws, from what, and where to confirm it."""

    name: Annotated[str, Field(min_length=1, max_length=200)]
    contract: Annotated[str, Field(min_length=1, max_length=300)]

    @field_validator("name", "contract", mode="before")
    @classmethod
    def one_line(cls, value: object) -> object:
        """Join lines and repeated spaces, so a message quotes the statement on one line."""
        return " ".join(value.split()) if isinstance(value, str) else value


class WithdrawalReceipt(PurchaseModel):
    """The number of a stored statement, its time, and whether a mail confirms it."""

    statement_id: str
    received_at: datetime
    confirmed_by_mail: bool
