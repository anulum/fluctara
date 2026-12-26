# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Memberships of test accounts
"""Give a test account a real membership through the demonstration checkout."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fluctara.api.v1 import billing

_SETTINGS = (
    "FLUCTARA_BILLING_DB_PATH",
    "POLAR_ACCESS_TOKEN",
    "POLAR_API_BASE",
    "POLAR_PRODUCT_PREMIUM_MONTHLY",
    "POLAR_PRODUCT_PRO_MONTHLY",
    "STRIPE_SECRET_KEY",
)


@contextmanager
def own_billing(folder: Path, **settings: str) -> Iterator[None]:
    """Keep the payments of a test in a folder of its own.

    Parameters
    ----------
    folder : Path
        Directory for the billing database.
    settings : str
        Provider settings of the test. Without them the demonstration checkout is active.
    """
    before = {name: os.environ.pop(name, None) for name in _SETTINGS}
    engine = billing._engine
    os.environ.update({"FLUCTARA_BILLING_DB_PATH": str(folder / "billing.db"), **settings})
    billing._engine = None
    try:
        yield
    finally:
        billing._engine = engine
        for name, value in before.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


def join_plan(user_id: str, tier: str = "PRO") -> None:
    """Buy a plan for an account in the billing store that is open now.

    Parameters
    ----------
    user_id : str
        Account that pays.
    tier : str
        ``PREMIUM`` or ``PRO``.
    """
    engine = billing.billing_engine()
    session = engine.create_checkout_session(user_id, tier)
    assert engine.complete_checkout(session.session_id, user_id) is not None
