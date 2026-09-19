# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator Role Resolution
"""Operator-role resolution for function-level authorisation (BFLA control).

Parts of the compat surface are *operator-shaped*: monitoring telemetry and
tenant-global expansion configuration expose or mutate state that belongs to
the deployment operator, not to any individual end user. Authentication alone
does not distinguish an operator from an ordinary authenticated caller, so
those routes need an explicit operator role check — otherwise any signed-in
user could read platform metrics or rewrite shared operator configuration
(a broken-function-level-authorisation defect).

Operators are configured out-of-band through the ``FLUCTARA_OPERATOR_USERS``
environment variable (a comma-separated list of user ids), mirroring the
existing ``FLUCTARA_ENTERPRISE_USERS`` tier allowlist read by the auth
middleware. The value is parsed fresh on every call so a deployment can rotate
the operator set without a restart, and tests can scope it per case.
"""

from __future__ import annotations

import os

OPERATOR_ENV = "FLUCTARA_OPERATOR_USERS"


def operator_ids() -> frozenset[str]:
    """Return the configured operator user ids, parsed from the environment.

    Empty and whitespace-only entries are dropped, so a blank or unset
    ``FLUCTARA_OPERATOR_USERS`` yields an empty set (no operators — the
    fail-closed default).
    """
    raw = os.environ.get(OPERATOR_ENV, "")
    return frozenset(uid.strip() for uid in raw.split(",") if uid.strip())


def is_operator(user_id: str) -> bool:
    """Return the configured role only while identity approval is not suspended."""
    if user_id not in operator_ids():
        return False
    from fluctara.platform.user_store_provider import get_user_store

    return not get_user_store().has_operator_suspension(user_id)
