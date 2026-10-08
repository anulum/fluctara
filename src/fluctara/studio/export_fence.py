# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account erasure fences for optional Studio processing
"""Retire optional export processing without overriding billing retention decisions."""

import hashlib
import sqlite3

from fluctara.billing.resource_ledger import ResourceConflict


class StudioExportAccountRetired(ResourceConflict):
    """A durable account-erasure fence prohibits new processing and product delivery."""


def studio_export_owner_ref(owner: str) -> str:
    """Return a value-free durable account reference, not a plaintext identity copy."""
    return hashlib.sha256(owner.encode("utf-8")).hexdigest()


def assert_studio_exports_open(db: sqlite3.Connection, owner: str) -> None:
    """Refuse retired account processing inside the caller's actual admission transaction.

    Parameters
    ----------
    db : sqlite3.Connection
        Connection whose validated schema includes studio-export-fences. Admission
        and dispatch callers already hold their write transaction; no commit occurs.
    owner : str
        Current authenticated owner or exact internal ledger owner.

    Raises
    ------
    StudioExportAccountRetired
        An erasure request permanently retired this account's optional Studio export
        processing. Billing retention records remain under their existing authority.
    """
    if db.execute(
        "SELECT 1 FROM studio_export_account_fences WHERE owner_ref=?",
        (studio_export_owner_ref(owner),),
    ).fetchone():
        raise StudioExportAccountRetired("Studio export processing was retired for this account")
