# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS and IAF consent and retention
"""Protect score writes and remove owner-scoped EVS and IAF state on withdrawal."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore, Profile
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.privacy.biometric_routes import is_biometric_name

_LOCKS = tuple(Lock() for _ in range(64))


@contextmanager
def score_write(user_id: str, carries_reading: bool) -> Iterator[None]:
    """Serialize the check and local mutation with account cleanup, including mixed writes."""
    from fluctara.api.v1.privacy import require_biometric_choice

    with _LOCKS[hash(user_id) % len(_LOCKS)]:
        if carries_reading:
            require_biometric_choice(user_id)
        yield


_SCORE_NAME = re.compile(
    r"(?:(?:average|avg|mean|peak|session|group)?evs(?:avg|average|peak|grade|score|scores|verified)?|"
    r"(?:estimated|alpha)?iaf(?:hz|estimate|sourcerecordid)?|"
    r"individualalphafreq(?:uency)?|alphapeak|measuredeffect)"
)
# A free-form setting is not a sensor channel. These controls can themselves be numeric.
_SETTING_NAME = re.compile(
    r"(?:heart(?:beat|rate)?|pulse|hrv|eeg|ecg|biometric)"
    r"(?:volume|notifications?|condition|alerts?|enabled|reminders?|settings?|preferences?)"
)


def _reading(key: str) -> bool:
    """Identify score and sensor names without treating independent controls as samples."""
    compact = re.sub(r"[\s._-]", "", unicodedata.normalize("NFKC", key).casefold())
    if _SETTING_NAME.fullmatch(compact):
        return False
    return bool(_SCORE_NAME.fullmatch(compact)) or is_biometric_name(key)


def has_readings(value: object) -> bool:
    """Inspect mappings inside lists as well as top-level fields. Null clears a field."""
    if isinstance(value, dict):
        return any(
            (_reading(key) and child is not None) or has_readings(child)
            for key, child in value.items()
        )
    return isinstance(value, list) and any(has_readings(child) for child in value)


def _clean(value: Any) -> Any:
    """Retain unrelated JSON siblings and list order while removing reading fields."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if not _reading(k)}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _scrub(store: PersistentEngineMixin, kind: str, user_id: str, key: str) -> int:
    """Redact through the owning codec and compare-and-set without recreating missing rows."""

    def redact(current: dict[str, Any]) -> dict[str, Any] | None:
        """Remove derived readings and retain the null fields required by the record type."""
        if not has_readings(current):
            return None
        cleaned: dict[str, Any] = _clean(current)
        if kind == "outcome":
            cleaned["evs_score"] = None
        if store._engine_name == "intelligence_adaptive" and kind == "profile":
            cleaned["individual_alpha_freq"] = None
        return cleaned

    if kind in {"profile", "preferences"} and store._load_owned(kind, key, user_id) is None:
        return 0
    return int(store._mutate(kind, key, redact, user_id=user_id) is not None)


def _scrub_history(db: Session, store: PersistentEngineMixin, kind: str, user_id: str) -> int:
    """Walk the owner's full history in bounded batches, independent of API page sizes."""
    ids = (
        select(GenericStore.entity_id, GenericStore.data_json)
        .where(
            GenericStore.engine == store._engine_name,
            GenericStore.entity_type == kind,
            GenericStore.user_id == user_id,
        )
        .order_by(GenericStore.entity_id)
        .limit(100)
    )
    removed = 0
    page = ids
    while rows := db.execute(page).all():
        for key, payload in rows:
            # Avoid a transaction per unaffected report. Recheck any match in the CAS callback.
            if has_readings(store._decode_payload(payload)):
                removed += _scrub(store, kind, user_id, key)
        page = ids.where(GenericStore.entity_id > rows[-1][0])
    return removed


def forget_scores(user_id: str, db: Session) -> int:
    """Remove projections and scrub mixed records without deleting safety flags or reports."""
    from fluctara.api.v1.coachcompat.state import forget_scores as clear_coach
    from fluctara.api.v1.thetagamma import theta_gamma_service
    from fluctara.intelligence.adaptive_compat import erase_user_data
    from fluctara.intelligence.adaptive_persistence import AdaptiveCompatStore
    from fluctara.intelligence.dose_persistence import DoseStore
    from fluctara.intelligence.washout_persistence import WashoutStore
    from fluctara.personalization.profile_store import UserPersonalizationStore
    from fluctara.protocolgen.blueprints import BlueprintGenerator

    with _LOCKS[hash(user_id) % len(_LOCKS)]:
        removed = clear_coach(user_id)
        removed += theta_gamma_service.manager.forget_iaf(user_id)
        removed += int(DoseStore(db)._delete_owned("model", user_id, user_id))
        removed += int(WashoutStore(db)._delete_owned("tracker", user_id, user_id))
        profile = UserPersonalizationStore(db)
        for kind in ("profile", "preferences"):
            removed += _scrub(profile, kind, user_id, user_id)
        removed += _scrub_history(db, BlueprintGenerator(db=db), "outcome", user_id)
        adaptive = AdaptiveCompatStore(db)
        changed = _scrub(adaptive, "profile", user_id, user_id)
        changed += _scrub_history(db, adaptive, "record", user_id)
        if changed:
            # Discard the hot copy. The next request reloads the preserved profile and history.
            erase_user_data(user_id)
        cleared = db.scalars(
            update(Profile)
            .where(Profile.user_id == user_id, Profile.iaf_hz.is_not(None))
            .values(iaf_hz=None)
            .returning(Profile.id)
        ).all()
        db.commit()
        return removed + changed + len(cleared)
