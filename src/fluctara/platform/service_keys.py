# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tenant-bound service credential authority
"""Issue, revoke and verify hash-only service keys against durable tenant state."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.orm import Session

from fluctara.db.orm.integration_identity import IntegrationServiceKeyRecord
from fluctara.multitenant.orm_tenants import ORMTenantStore
from fluctara.refusals import RequestRefusal

CONTRACT_READ_SCOPE = "integration.contract.read"
SUPPORTED_SCOPES = frozenset({CONTRACT_READ_SCOPE})
_KEY_FORMAT = re.compile(r"\Afls1\.([0-9a-f]{32})\.([A-Za-z0-9_-]{43})\Z")


class ServiceKeyRefusal(Exception):
    """An expected credential or admission refusal with an HTTP-safe reason."""

    def __init__(self, status_code: int, detail: str) -> None:
        """Carry the HTTP status and the reason a caller may read."""
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class ServiceIdentity:
    """Verified tenant identity for one admitted service request."""

    tenant_id: str
    key_id: str
    rate_limit_per_minute: int


def _tenant_owner(db: Session, tenant_id: str, owner_id: str) -> bool:
    """Check the current durable tenant owner, never a caller-supplied role."""
    db.expire_all()
    tenant = ORMTenantStore(db=db).get_tenant(tenant_id)
    return tenant is not None and tenant.get("owner_id") == owner_id


def _visible_key(record: IntegrationServiceKeyRecord) -> dict[str, object]:
    """Project metadata without the stored digest or raw key."""
    return {
        "key_id": record.key_id,
        "tenant_id": record.tenant_id,
        "label": record.label,
        "scopes": json.loads(record.scopes_json),
        "rate_limit_per_minute": record.rate_limit_per_minute,
        "created_at": record.created_at.isoformat(),
        "revoked_at": record.revoked_at.isoformat() if record.revoked_at else None,
    }


def issue_service_key(
    db: Session,
    *,
    tenant_id: str,
    owner_id: str,
    label: str,
    scopes: list[str],
    rate_limit_per_minute: int,
) -> dict[str, object]:
    """Issue one high-entropy key to the current tenant owner, showing it once.

    The database receives only a SHA-256 digest of the independent 256-bit
    random secret. A fast digest is appropriate for this generated secret, not
    for a human password. The caller must keep the returned key outside logs.
    """
    if not _tenant_owner(db, tenant_id, owner_id):
        raise ServiceKeyRefusal(404, "Tenant not found")
    if not label or len(label) > 80 or not (1 <= rate_limit_per_minute <= 120):
        raise RequestRefusal("Invalid service-key label or rate limit")
    if len(scopes) > 1 or any(scope not in SUPPORTED_SCOPES for scope in scopes):
        raise RequestRefusal("Unsupported service-key scope")
    secret = secrets.token_urlsafe(32)
    record = IntegrationServiceKeyRecord(
        key_id=secrets.token_hex(16),
        tenant_id=tenant_id,
        issuing_owner_id=owner_id,
        label=label,
        secret_sha256=hashlib.sha256(secret.encode("ascii")).hexdigest(),
        scopes_json=json.dumps(sorted(set(scopes))),
        rate_limit_per_minute=rate_limit_per_minute,
        created_at=datetime.now(UTC),
        window_epoch_minute=0,
        window_count=0,
    )
    try:
        db.add(record)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {**_visible_key(record), "service_key": f"fls1.{record.key_id}.{secret}"}


def list_service_keys(
    db: Session, *, tenant_id: str, owner_id: str, before: str | None = None, limit: int = 100
) -> tuple[list[dict[str, object]], str | None]:
    """Page tenant key metadata by a stable creation-time/key-id cursor."""
    if not _tenant_owner(db, tenant_id, owner_id):
        raise ServiceKeyRefusal(404, "Tenant not found")
    statement = select(IntegrationServiceKeyRecord).where(
        IntegrationServiceKeyRecord.tenant_id == tenant_id
    )
    if before is not None:
        cursor = db.get(IntegrationServiceKeyRecord, before)
        if cursor is None or cursor.tenant_id != tenant_id:
            raise ServiceKeyRefusal(400, "Invalid service-key cursor")
        statement = statement.where(
            or_(
                IntegrationServiceKeyRecord.created_at < cursor.created_at,
                and_(
                    IntegrationServiceKeyRecord.created_at == cursor.created_at,
                    IntegrationServiceKeyRecord.key_id < cursor.key_id,
                ),
            )
        )
    records = db.scalars(
        statement.order_by(
            IntegrationServiceKeyRecord.created_at.desc(),
            IntegrationServiceKeyRecord.key_id.desc(),
        ).limit(limit + 1)
    ).all()
    page = records[:limit]
    next_cursor = page[-1].key_id if len(records) > limit else None
    return [_visible_key(record) for record in page], next_cursor


def revoke_service_key(
    db: Session, *, tenant_id: str, owner_id: str, key_id: str
) -> dict[str, object]:
    """Persist revocation; every later service read checks the same row."""
    if not _tenant_owner(db, tenant_id, owner_id):
        raise ServiceKeyRefusal(404, "Tenant not found")
    record = db.get(IntegrationServiceKeyRecord, key_id)
    if record is None or record.tenant_id != tenant_id:
        raise ServiceKeyRefusal(404, "Service key not found")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
    return _visible_key(record)


def authorise_service_key(
    db: Session, *, raw_key: str, tenant_id: str, scope: str = CONTRACT_READ_SCOPE
) -> ServiceIdentity:
    """Verify secret, current tenant and scope, then atomically spend one quota unit."""
    match = _KEY_FORMAT.fullmatch(raw_key)
    if match is None:
        raise ServiceKeyRefusal(401, "Invalid service credential")
    key_id, secret = match.groups()
    db.expire_all()
    record = db.get(IntegrationServiceKeyRecord, key_id)
    if record is None or not hmac.compare_digest(
        hashlib.sha256(secret.encode("ascii")).hexdigest(), record.secret_sha256
    ):
        raise ServiceKeyRefusal(401, "Invalid service credential")
    if record.revoked_at is not None:
        raise ServiceKeyRefusal(401, "Service credential withdrawn")
    if record.tenant_id != tenant_id:
        raise ServiceKeyRefusal(404, "Tenant not found")
    if not _tenant_owner(db, tenant_id, record.issuing_owner_id):
        raise ServiceKeyRefusal(401, "Service credential withdrawn")
    if scope not in json.loads(record.scopes_json):
        raise ServiceKeyRefusal(403, "Service capability not granted")

    minute = int(time.time() // 60)
    # A single conditional UPDATE is the admission decision across processes.
    # Revocation and the per-minute counter are rechecked by the database.
    consumed = (
        db.connection()
        .execute(
            update(IntegrationServiceKeyRecord)
            .where(
                IntegrationServiceKeyRecord.key_id == key_id,
                IntegrationServiceKeyRecord.revoked_at.is_(None),
                or_(
                    IntegrationServiceKeyRecord.window_epoch_minute < minute,
                    IntegrationServiceKeyRecord.window_count
                    < IntegrationServiceKeyRecord.rate_limit_per_minute,
                ),
            )
            .values(
                window_count=case(
                    (IntegrationServiceKeyRecord.window_epoch_minute < minute, 1),
                    else_=IntegrationServiceKeyRecord.window_count + 1,
                ),
                window_epoch_minute=minute,
            )
        )
        .rowcount
    )
    db.commit()
    if consumed != 1:
        db.expire_all()
        current = db.get(IntegrationServiceKeyRecord, key_id)
        if current is None or current.revoked_at is not None:
            raise ServiceKeyRefusal(401, "Service credential withdrawn")
        raise ServiceKeyRefusal(429, "Service request rate exceeded")
    return ServiceIdentity(
        tenant_id=tenant_id,
        key_id=key_id,
        rate_limit_per_minute=record.rate_limit_per_minute,
    )
