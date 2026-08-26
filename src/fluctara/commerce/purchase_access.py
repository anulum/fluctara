# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Access
"""Encrypted payer custody, passwordless recovery, and private object authorization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.commerce.object_storage import PrivateObjectDelivery
from fluctara.commerce.store import CommerceStore, CommerceTransitionError
from fluctara.contracts.checkout import ProviderEvent
from fluctara.contracts.commerce import (
    ClaimOrder,
    Entitlement,
    EntitlementState,
    OrderCreated,
    OrderView,
)
from fluctara.contracts.programme_catalogue import ProgrammeAsset
from fluctara.contracts.purchase_access import (
    PublicPurchaseCreate,
    PurchaseAccessState,
    PurchaseAsset,
    PurchaseDownloadAuthorization,
    PurchaseRecoveryAccepted,
    PurchaseSession,
)
from fluctara.db.models import (
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    ProgrammeAssetRecord,
)
from fluctara.mail.bootstrap import ensure_purchase_access_mail_contract
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore

ACCESS_LIFETIME = timedelta(hours=24)
SESSION_LIFETIME = timedelta(minutes=30)
RECOVERY_WINDOW = timedelta(hours=24)
MAX_RECOVERIES_PER_WINDOW = 5
_SEAL_PREFIX = "purchase1:"
_SEAL_AAD = b"fluctara-passwordless-purchase-v1"


class PurchaseAccessError(RuntimeError):
    """Base class for passwordless purchase failures."""


class PurchaseAccessNotFound(PurchaseAccessError):
    """A bearer token is absent, invalid, or outside active custody."""


class PurchaseAccessConflict(PurchaseAccessError):
    """Idempotent purchase identity conflicts with immutable prior input."""


class PurchaseAccessGone(PurchaseAccessError):
    """A once-valid passwordless access path has expired or been revoked."""


class PurchaseAccessUnavailable(PurchaseAccessError):
    """Required encrypted custody or downstream delivery is unavailable."""


class PurchaseAccessService:
    """Own encrypted guest identity and short-lived access to one paid asset."""

    def __init__(
        self,
        db: Session,
        *,
        store: CommerceStore,
        token_key: bytes,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
        access_base_url: str,
        object_delivery: PrivateObjectDelivery | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if len(token_key) < 32:
            raise ValueError("purchase-access token key must contain at least 32 bytes")
        parsed = urlparse(access_base_url)
        if (
            not access_base_url.endswith("/")
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or (
                parsed.scheme != "https"
                and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"})
            )
        ):
            raise ValueError("purchase-access base URL must be an absolute HTTPS directory")
        self._db = db
        self._store = store
        self._key = token_key
        self._mail_store = mail_store
        self._mail = mail_service
        self._base_url = access_base_url
        self._objects = object_delivery
        self._now = now or (lambda: datetime.now(UTC))

    @property
    def object_delivery_configured(self) -> bool:
        """Return whether private object authorization is available."""

        return self._objects is not None

    def resolve_asset(
        self,
        merchant_id: str,
        order: OrderCreated,
        asset_map: Mapping[str, str],
    ) -> ProgrammeAsset:
        """Resolve an exact configured delivery asset for the immutable order SKU."""

        asset_id = asset_map.get(order.order.sku_id)
        if not asset_id:
            raise CommerceTransitionError("order SKU has no private delivery asset mapping")
        row = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.asset_id == asset_id,
            )
            .first()
        )
        if row is None:
            raise CommerceTransitionError("private delivery asset is not registered")
        asset = ProgrammeAsset.model_validate_json(row.asset_json)
        if (
            asset.programme_id != order.order.programme_id
            or asset.version != order.order.programme_version
            or asset.role.value not in {"source_master", "encoded_variant"}
            or asset.byte_length < 1
        ):
            raise CommerceTransitionError("private delivery asset does not match the order")
        return asset

    def prepare(
        self,
        merchant_id: str,
        created: OrderCreated,
        request: PublicPurchaseCreate,
        asset: ProgrammeAsset,
    ) -> str:
        """Persist encrypted guest custody before contacting the checkout provider."""

        if created.order.purchaser_user_id is not None or created.claim_token is None:
            raise CommerceTransitionError("passwordless purchase requires an unbound guest order")
        purchase_id = (
            "purchase-" + self._derive("purchase-id", merchant_id, request.idempotency_key)[:40]
        )
        consent = json.dumps(
            {
                "immediate_digital_delivery_requested": (
                    request.immediate_digital_delivery_requested
                ),
                "media_licence_version": request.media_licence_version,
                "statutory_rights_notice_acknowledged": (
                    request.statutory_rights_notice_acknowledged
                ),
                "statutory_rights_notice_version": request.statutory_rights_notice_version,
                "terms_version": request.terms_version,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        email = request.email
        immutable = {
            "order_id": created.order.order_id,
            "email_digest": self._email_digest(email),
            "consent_sha256": hashlib.sha256(consent.encode()).hexdigest(),
            "asset_id": asset.asset_id,
            "asset_sha256": asset.artifact_sha256,
        }
        existing = self._purchase_row(merchant_id, purchase_id)
        if existing is not None:
            if any(getattr(existing, key) != value for key, value in immutable.items()):
                raise PurchaseAccessConflict("purchase idempotency identity conflicts")
            return purchase_id
        now = self._utcnow()
        self._db.add(
            CommercePurchaseAccessRecord(
                merchant_id=merchant_id,
                purchase_id=purchase_id,
                order_id=created.order.order_id,
                email_digest=immutable["email_digest"],
                email_ciphertext=self._seal(email),
                claim_token_ciphertext=self._seal(created.claim_token),
                consent_json=consent,
                consent_sha256=immutable["consent_sha256"],
                asset_id=asset.asset_id,
                asset_sha256=asset.artifact_sha256,
                state=PurchaseAccessState.AWAITING_PAYMENT,
                access_generation=0,
                session_generation=0,
                recovery_count=0,
                created_at=now,
                updated_at=now,
            )
        )
        self._commit("purchase identity already exists")
        return purchase_id

    def bind_checkout(self, merchant_id: str, purchase_id: str, checkout_id: str) -> None:
        """Bind prepared guest custody to its exact provider checkout once."""

        row = self._required_purchase(merchant_id, purchase_id)
        if row.checkout_id not in {None, checkout_id}:
            raise PurchaseAccessConflict("purchase is bound to another checkout")
        if row.checkout_id is None:
            row.checkout_id = checkout_id
            row.updated_at = self._utcnow()
            self._commit("purchase checkout binding conflicts")

    def capture_payer(self, merchant_id: str, event: ProviderEvent) -> None:
        """Verify and encrypt the payer address before PII-minimised journaling."""

        row = self._order_purchase(merchant_id, event.order_id)
        if row is None:
            return
        if not event.customer_email or not event.customer_email_verified:
            raise CommerceTransitionError("paid purchase has no verified payer email")
        if not hmac.compare_digest(row.email_digest, self._email_digest(event.customer_email)):
            raise CommerceTransitionError("provider payer email does not match checkout custody")
        if row.payer_verified_at is None:
            row.email_ciphertext = self._seal(event.customer_email)
            row.payer_verified_at = event.occurred_at
            row.updated_at = self._utcnow()
            self._commit("payer identity custody conflicts")

    def activate_paid(self, merchant_id: str, event: ProviderEvent) -> None:
        """Activate one paid guest purchase and queue its replay-stable access link."""

        row = self._order_purchase(merchant_id, event.order_id)
        if row is None:
            return
        if row.payer_verified_at is None:
            raise CommerceTransitionError("paid purchase payer identity was not verified")
        entitlement = self._entitlement(merchant_id, event.order_id)
        if entitlement.state not in {EntitlementState.PENDING_CLAIM, EntitlementState.ACTIVE}:
            raise CommerceTransitionError("paid purchase entitlement is not active")
        if row.state in {PurchaseAccessState.REFUNDED, PurchaseAccessState.REVOKED}:
            raise CommerceTransitionError("revoked purchase cannot be reactivated")
        now = self._utcnow()
        if row.state != PurchaseAccessState.ACTIVE or row.access_token_digest is None:
            row.state = PurchaseAccessState.ACTIVE
            row.access_generation += 1
            token = self._access_token(row)
            row.access_token_digest = self._token_digest(token)
            row.access_expires_at = now + ACCESS_LIFETIME
            row.activated_at = row.activated_at or now
            row.updated_at = now
            self._commit("purchase activation conflicts")
        self._queue_access(row)

    def revoke_from_refund(self, merchant_id: str, event: ProviderEvent) -> None:
        """Revoke every passwordless bearer after a verified full refund."""

        row = self._order_purchase(merchant_id, event.order_id)
        if row is None:
            return
        row.state = PurchaseAccessState.REFUNDED
        row.access_token_digest = None
        row.access_expires_at = None
        row.session_token_digest = None
        row.session_expires_at = None
        row.updated_at = self._utcnow()
        self._commit("purchase refund revocation conflicts")

    def recover(self, merchant_id: str, email: str) -> PurchaseRecoveryAccepted:
        """Reissue active links without revealing whether the email has a purchase."""

        now = self._utcnow()
        with self._db.no_autoflush:
            rows = (
                self._db.query(CommercePurchaseAccessRecord)
                .filter(
                    CommercePurchaseAccessRecord.merchant_id == merchant_id,
                    CommercePurchaseAccessRecord.email_digest == self._email_digest(email),
                    CommercePurchaseAccessRecord.state == PurchaseAccessState.ACTIVE,
                )
                .order_by(CommercePurchaseAccessRecord.created_at)
                .all()
            )
        queued: list[CommercePurchaseAccessRecord] = []
        for row in rows:
            started = (
                None
                if row.recovery_window_started_at is None
                else self._utc(row.recovery_window_started_at)
            )
            if started is None or started + RECOVERY_WINDOW <= now:
                row.recovery_window_started_at = now
                row.recovery_count = 0
            if row.recovery_count >= MAX_RECOVERIES_PER_WINDOW:
                continue
            row.recovery_count += 1
            row.access_generation += 1
            token = self._access_token(row)
            row.access_token_digest = self._token_digest(token)
            row.access_expires_at = now + ACCESS_LIFETIME
            row.updated_at = now
            queued.append(row)
        if queued:
            self._commit("purchase recovery conflicts")
            for row in queued:
                self._queue_access(row)
        return PurchaseRecoveryAccepted()

    def exchange(self, merchant_id: str, token: str) -> PurchaseSession:
        """Consume one emailed token and issue a short passwordless vault session."""

        row = self._row_by_token(merchant_id, "access_token_digest", token)
        now = self._utcnow()
        if row.state != PurchaseAccessState.ACTIVE:
            raise PurchaseAccessGone("purchase access is no longer active")
        if row.access_expires_at is None or self._utc(row.access_expires_at) <= now:
            raise PurchaseAccessGone("purchase access link has expired")
        row.access_token_digest = None
        row.access_expires_at = None
        row.session_generation += 1
        session_token = self._session_token(row)
        row.session_token_digest = self._token_digest(session_token)
        row.session_expires_at = now + SESSION_LIFETIME
        row.updated_at = now
        self._commit("purchase access exchange conflicts")
        return self._session(row, session_token)

    def session(self, merchant_id: str, session_token: str) -> PurchaseSession:
        """Read an active passwordless vault session without rotating it."""

        row = self._active_session_row(merchant_id, session_token)
        return self._session(row, session_token)

    def authorize_download(
        self, merchant_id: str, session_token: str, asset_id: str
    ) -> PurchaseDownloadAuthorization:
        """Verify purchase, entitlement, object metadata, and issue a bounded GET."""

        row = self._active_session_row(merchant_id, session_token)
        asset = self._asset(row)
        if asset.asset_id != asset_id:
            raise PurchaseAccessNotFound("purchased asset not found")
        if self._objects is None:
            raise PurchaseAccessUnavailable("private object delivery is not configured")
        authorization = self._objects.authorize(asset, now=self._utcnow())
        return PurchaseDownloadAuthorization(
            asset=asset,
            download_url=authorization.url,
            expires_at=authorization.expires_at,
        )

    def claim(
        self,
        merchant_id: str,
        user_id: str,
        session_token: str,
        idempotency_key: str,
    ) -> OrderView:
        """Bind the guest order to an authenticated account through its vault session."""

        row = self._active_session_row(merchant_id, session_token)
        return self._store.claim_order(
            merchant_id,
            user_id,
            ClaimOrder(
                idempotency_key=idempotency_key,
                order_id=row.order_id,
                claim_token=self._unseal(row.claim_token_ciphertext),
            ),
        )

    def _active_session_row(
        self, merchant_id: str, session_token: str
    ) -> CommercePurchaseAccessRecord:
        row = self._row_by_token(merchant_id, "session_token_digest", session_token)
        now = self._utcnow()
        if row.state != PurchaseAccessState.ACTIVE:
            raise PurchaseAccessGone("purchase access is no longer active")
        if row.session_expires_at is None or self._utc(row.session_expires_at) <= now:
            raise PurchaseAccessGone("purchase session has expired")
        entitlement = self._entitlement(merchant_id, row.order_id)
        if entitlement.state not in {EntitlementState.PENDING_CLAIM, EntitlementState.ACTIVE}:
            raise PurchaseAccessGone("purchase entitlement is no longer active")
        return row

    def _session(self, row: CommercePurchaseAccessRecord, token: str) -> PurchaseSession:
        entitlement = self._entitlement(row.merchant_id, row.order_id)
        return PurchaseSession(
            purchase_id=row.purchase_id,
            order_id=row.order_id,
            programme_id=entitlement.programme_id,
            programme_version=entitlement.programme_version,
            asset=self._asset(row),
            session_token=token,
            expires_at=self._utc(cast(datetime, row.session_expires_at)),
        )

    def _asset(self, row: CommercePurchaseAccessRecord) -> PurchaseAsset:
        asset_row = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == row.merchant_id,
                ProgrammeAssetRecord.asset_id == row.asset_id,
            )
            .first()
        )
        if asset_row is None:
            raise PurchaseAccessUnavailable("purchased asset metadata is unavailable")
        asset = ProgrammeAsset.model_validate_json(asset_row.asset_json)
        if asset.artifact_sha256 != row.asset_sha256 or asset.byte_length < 1:
            raise PurchaseAccessUnavailable("purchased asset metadata has drifted")
        return PurchaseAsset(
            asset_id=asset.asset_id,
            artifact_sha256=asset.artifact_sha256,
            byte_length=asset.byte_length,
            media_type=asset.media_type,
        )

    def _entitlement(self, merchant_id: str, order_id: str) -> Entitlement:
        row = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.order_id == order_id,
            )
            .first()
        )
        if row is None:
            raise CommerceTransitionError("paid purchase entitlement is missing")
        return Entitlement.model_validate_json(row.snapshot_json)

    def _queue_access(self, row: CommercePurchaseAccessRecord) -> None:
        ensure_purchase_access_mail_contract(self._mail_store)
        token = self._access_token(row)
        self._mail.queue_template(
            MailQueueRequest(
                template_key="purchase.passwordless_access",
                message_class="product_notice",
                sender_role="no-reply",
                to_email=self._unseal(row.email_ciphertext),
                user_id=None,
                locale="en",
                variables={"access_url": f"{self._base_url}{token}"},
                idempotency_key=f"purchase-access:{row.purchase_id}:{row.access_generation}",
                metadata={
                    "purchase_id": row.purchase_id,
                    "purpose": "passwordless_purchase_access",
                },
            )
        )

    def _purchase_row(
        self, merchant_id: str, purchase_id: str
    ) -> CommercePurchaseAccessRecord | None:
        return (
            self._db.query(CommercePurchaseAccessRecord)
            .filter(
                CommercePurchaseAccessRecord.merchant_id == merchant_id,
                CommercePurchaseAccessRecord.purchase_id == purchase_id,
            )
            .first()
        )

    def _required_purchase(
        self, merchant_id: str, purchase_id: str
    ) -> CommercePurchaseAccessRecord:
        row = self._purchase_row(merchant_id, purchase_id)
        if row is None:
            raise PurchaseAccessNotFound("purchase not found")
        return row

    def _order_purchase(
        self, merchant_id: str, order_id: str
    ) -> CommercePurchaseAccessRecord | None:
        return (
            self._db.query(CommercePurchaseAccessRecord)
            .filter(
                CommercePurchaseAccessRecord.merchant_id == merchant_id,
                CommercePurchaseAccessRecord.order_id == order_id,
            )
            .first()
        )

    def _row_by_token(
        self, merchant_id: str, field: str, token: str
    ) -> CommercePurchaseAccessRecord:
        column = getattr(CommercePurchaseAccessRecord, field)
        digest = self._token_digest(token)
        row = (
            self._db.query(CommercePurchaseAccessRecord)
            .filter(
                CommercePurchaseAccessRecord.merchant_id == merchant_id,
                column == digest,
            )
            .first()
        )
        if row is None or not hmac.compare_digest(str(getattr(row, field)), digest):
            raise PurchaseAccessNotFound("purchase access not found")
        return row

    def _access_token(self, row: CommercePurchaseAccessRecord) -> str:
        return self._derive("access", row.merchant_id, row.purchase_id, str(row.access_generation))

    def _session_token(self, row: CommercePurchaseAccessRecord) -> str:
        return self._derive(
            "session", row.merchant_id, row.purchase_id, str(row.session_generation)
        )

    def _email_digest(self, email: str) -> str:
        return hmac.new(self._key, b"email\0" + email.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _token_digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _derive(self, purpose: str, *values: str) -> str:
        payload = "\0".join((purpose, *values)).encode()
        digest = hmac.new(self._key, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    def _seal(self, value: str) -> str:
        nonce = os.urandom(12)
        key = hashlib.sha256(self._key + b"purchase-email-claim-aesgcm-v1").digest()
        ciphertext = AESGCM(key).encrypt(nonce, value.encode(), _SEAL_AAD)
        return _SEAL_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode()

    def _unseal(self, value: str) -> str:
        if not value.startswith(_SEAL_PREFIX):
            raise PurchaseAccessUnavailable("purchase custody format is unsupported")
        try:
            raw = base64.urlsafe_b64decode(value.removeprefix(_SEAL_PREFIX).encode())
            if len(raw) <= 12:
                raise ValueError
            key = hashlib.sha256(self._key + b"purchase-email-claim-aesgcm-v1").digest()
            return AESGCM(key).decrypt(raw[:12], raw[12:], _SEAL_AAD).decode()
        except (InvalidTag, UnicodeDecodeError, ValueError) as exc:
            raise PurchaseAccessUnavailable("purchase custody failed authentication") from exc

    def _commit(self, message: str) -> None:
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise PurchaseAccessConflict(message) from exc

    def _utcnow(self) -> datetime:
        return self._utc(self._now())

    @staticmethod
    def _utc(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
