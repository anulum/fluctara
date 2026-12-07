# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Health Analytics Compat Store
"""Persistent, sealed store for the ``/api/v3/health-analytics`` compat surface.

The Phase 58 predictive-health compat routes kept every health metric, risk
profile, cohort, intervention and forecast in five process-local dictionaries,
so a restart wiped that protected health information and it lived in plaintext in
memory. This store moves the state into the shared
:class:`~fluctara.db.models.GenericStore` and seals the payload at rest (see
:mod:`fluctara.db.field_seal`), so the PHI survives a restart and is encrypted on
disk when a PHI key is configured.

Five logical entity types are persisted:

``metrics`` / ``forecasts``
    One row per user, keyed by *and* owned by that user id, wrapping the user's
    append-only list of health metrics / forecasts in an ``{"items": [...]}``
    payload (GenericStore stores a JSON object). Per-user confidentiality is
    enforced at the route (the vestigial ``{path_user_id}`` is ignored and the
    bearer-token subject is used), exactly as the original in-memory design did.

``risk``
    One row per user, keyed by *and* owned by that user id, holding the derived
    risk profile.

``cohort`` / ``intervention``
    Keyed by the object id and *owned* by its creator (the
    ``GenericStore.user_id`` column, folding in the original ``_cohort_owners`` /
    ``_intervention_owners`` side tables). A non-owner read folds to the same
    ``None`` a missing id returns, so ids cannot be probed.

PHI writes also append an :class:`~fluctara.db.models.AuditEntry` recording
*that* the write happened — never the values — so the audit trail carries no
plaintext PHI. When no database session is bound (the ``db=None`` fallback used
by tests and CLI) the mixin keeps plain dicts and the audit write is skipped.

Note the intentional aggregate reads (``cohort`` summary, ``intervention``
effectiveness) still resolve the *named* users' metrics / risk by id via the
non-owner-scoped :meth:`get_risk` / :meth:`list_metrics` — the documented,
contract-locked residual carried over verbatim from the in-memory module. This
store changes persistence and sealing, not that authorisation surface.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import AuditEntry
from fluctara.db.persistent import PersistentEngineMixin

# Ceiling for the platform-wide aggregate scans (status / population summary /
# risk distribution) and the owner-scoped object lists. Sealed rows cannot be
# aggregated in SQL on their JSON payload, so these unseal and scan; the bound
# keeps that finite and avoids silently capping a list at the mixin default.
_SCAN_LIMIT = 100_000


class ORMHealthAnalyticsCompatStore(PersistentEngineMixin):
    """Sealed persistence for health metrics, risk, cohorts, interventions, forecasts.

    Unique ``_engine_name`` so it never collides with the ``predictive`` /
    ``analytics`` stores on the shared table; ``_seal_at_rest`` is enabled because
    every entity type carries PHI.
    """

    _engine_name = "healthanalytics_compat"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the sealed health-analytics store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    # -- per-user metric list -------------------------------------------------

    def list_metrics(self, user_id: str) -> list[dict[str, Any]]:
        """Return the user's recorded metrics (empty list when none)."""
        row = self._load("metrics", user_id)
        return list(row["items"]) if row else []

    def append_metric(self, user_id: str, entry: dict[str, Any]) -> None:
        """Append one metric to the user's list, owned by that user."""
        items = self.list_metrics(user_id)
        items.append(entry)
        self._store("metrics", user_id, {"items": items}, user_id=user_id)

    # -- per-user risk profile ------------------------------------------------

    def get_risk(self, user_id: str) -> dict[str, Any] | None:
        """Return a user's risk profile by id (used both for the owner's own read
        and for the documented aggregate reads over named cohort members)."""
        return self._load("risk", user_id)

    def save_risk(self, user_id: str, profile: dict[str, Any]) -> None:
        """Persist a user's risk profile, owned by that user."""
        self._store("risk", user_id, profile, user_id=user_id)

    # -- per-user forecast list -----------------------------------------------

    def list_forecasts(self, user_id: str) -> list[dict[str, Any]]:
        """Return the user's forecasts (empty list when none)."""
        row = self._load("forecasts", user_id)
        return list(row["items"]) if row else []

    def append_forecast(self, user_id: str, forecast: dict[str, Any]) -> None:
        """Append one forecast to the user's list, owned by that user."""
        items = self.list_forecasts(user_id)
        items.append(forecast)
        self._store("forecasts", user_id, {"items": items}, user_id=user_id)

    # -- cohorts (owner-scoped) ----------------------------------------------

    def get_owned_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        """Return the caller's own cohort, or ``None`` (foreign == missing)."""
        return self._load_owned("cohort", cohort_id, user_id)

    def save_cohort(self, cohort: dict[str, Any], user_id: str) -> None:
        """Persist a cohort under its id, owned by ``user_id``."""
        self._store("cohort", cohort["cohort_id"], cohort, user_id=user_id)

    def list_cohorts(self, user_id: str) -> list[dict[str, Any]]:
        """List the caller's own cohorts."""
        return self._list_entities("cohort", user_id=user_id, limit=_SCAN_LIMIT)

    def count_cohorts(self) -> int:
        """Count cohorts across all owners (global status gauge)."""
        return self._count_entities("cohort")

    # -- interventions (owner-scoped) ----------------------------------------

    def get_owned_intervention(self, intv_id: str, user_id: str) -> dict[str, Any] | None:
        """Return the caller's own intervention, or ``None`` (foreign == missing)."""
        return self._load_owned("intervention", intv_id, user_id)

    def save_intervention(self, intervention: dict[str, Any], user_id: str) -> None:
        """Persist an intervention under its id, owned by ``user_id``."""
        self._store("intervention", intervention["intervention_id"], intervention, user_id=user_id)

    def list_interventions(self, user_id: str) -> list[dict[str, Any]]:
        """List the caller's own interventions."""
        return self._list_entities("intervention", user_id=user_id, limit=_SCAN_LIMIT)

    def count_interventions(self) -> int:
        """Count interventions across all owners (global status gauge)."""
        return self._count_entities("intervention")

    # -- platform-wide aggregates (status / population / distribution) --------

    def users_with_metrics(self) -> int:
        """Count users who have recorded at least one metric."""
        return self._count_entities("metrics")

    def total_metric_count(self) -> int:
        """Sum the metric counts across every user (unseal-scans metric rows)."""
        rows = self._list_entities("metrics", limit=_SCAN_LIMIT)
        return sum(len(r["items"]) for r in rows)

    def all_risk_profiles(self) -> list[dict[str, Any]]:
        """Return every stored risk profile (unseal-scans risk rows)."""
        return self._list_entities("risk", limit=_SCAN_LIMIT)

    # -- audit ----------------------------------------------------------------

    def record_audit(
        self,
        action: str,
        user_id: str,
        resource_type: str,
        resource_id: str,
    ) -> None:
        """Append a PHI-write audit entry (metadata only, never values).

        No-op on the ``db=None`` in-memory fallback.
        """
        if self._db is None:
            return
        entry = AuditEntry(
            action=action,
            user_id=user_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
        self._db.add(entry)
        self._commit()
