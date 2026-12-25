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
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.commerce.object_storage import ObjectStorageError, PrivateObjectDelivery
from fluctara.commerce.protected_file_delivery import (
    ProtectedFileDelivery,
    ProtectedFileError,
    ProtectedFileGone,
    ProtectedFileNotFound,
    ProtectedFileRangeError,
    ProtectedFileSlice,
    ProtectedFileUnavailable,
)
from fluctara.commerce.purchase_policy import has_current_contract, purchase_access_ends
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
    PurchasedFile,
    PurchaseDownloadAuthorization,
    PurchaseRecoveryAccepted,
    PurchaseSession,
)
from fluctara.db.models import (
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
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


class PurchaseAccessWindowExpired(PurchaseAccessGone):
    """The purchase's absolute download window has ended."""


class PurchaseAccessUnavailable(PurchaseAccessError):
    """Required encrypted custody or downstream delivery is unavailable."""


class PurchaseAccessRangeError(PurchaseAccessError):
    """A requested protected-file byte range is malformed or unsatisfiable."""


class PurchaseAccessService:
    """Own encrypted guest identity and short-lived access to one purchased set."""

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
        file_delivery: ProtectedFileDelivery | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Wire guest access to ``store``, the mail queue, and the optional delivery back ends.

        ``object_delivery`` serves purchases held in private object storage, and ``file_delivery``
        serves those held in protected files. ``now`` replaces the UTC clock in tests.

        Parameters
        ----------
        db : Session
            Database session used for persistence.
        store : CommerceStore
            Persistence service for the account's records.
        token_key : bytes
            Key used to sign or verify access tokens.
        mail_store : SQLiteMailStore
            Durable store for outgoing mail contracts.
        mail_service : MailService
            Service responsible for delivering purchase notices.
        access_base_url : str
            Base URL used to build purchase access links.
        object_delivery : PrivateObjectDelivery | None
            Service that grants access to purchased objects.
        file_delivery : ProtectedFileDelivery | None
            Service that issues protected file downloads.
        now : Callable[[], datetime] | None
            Clock or reference time for the operation.

        Raises
        ------
        ValueError
            When ``token_key`` is shorter than 32 bytes, or ``access_base_url`` is not an HTTPS
            directory (ending in ``/``, with no credentials, query or fragment). Plain HTTP is
            accepted only for ``localhost`` and ``127.0.0.1``.
        """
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
        self._files = file_delivery
        self._now = now or (lambda: datetime.now(UTC))

    @property
    def delivery_configured(self) -> bool:
        """Return whether exactly one protected delivery backend is available."""
        return (self._objects is None) != (self._files is None)

    def resolve_assets(
        self,
        merchant_id: str,
        order: OrderCreated,
        asset_map: Mapping[str, tuple[str, ...]],
    ) -> tuple[ProgrammeAsset, ...]:
        """Resolve the complete configured delivery set for the immutable order SKU."""
        asset_ids = asset_map.get(order.order.sku_id)
        if not asset_ids:
            raise CommerceTransitionError("order SKU has no private delivery asset-set mapping")
        rows = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.asset_id.in_(asset_ids),
            )
            .order_by(ProgrammeAssetRecord.asset_id)
            .all()
        )
        if len(rows) != len(asset_ids):
            raise CommerceTransitionError("private delivery asset set is not fully registered")
        assets = tuple(ProgrammeAsset.model_validate_json(row.asset_json) for row in rows)
        if tuple(asset.asset_id for asset in assets) != tuple(sorted(asset_ids)) or any(
            asset.programme_id != order.order.programme_id
            or asset.version != order.order.programme_version
            or asset.role.value not in {"source_master", "encoded_variant"}
            or asset.byte_length < 1
            for asset in assets
        ):
            raise CommerceTransitionError("private delivery asset set does not match the order")
        return assets

    def prepare(
        self,
        merchant_id: str,
        created: OrderCreated,
        request: PublicPurchaseCreate,
        assets: tuple[ProgrammeAsset, ...],
    ) -> str:
        """Persist encrypted guest custody before contacting the checkout provider."""
        if not has_current_contract(request):
            raise CommerceTransitionError("purchase contract versions are not current")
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
        }
        existing = self._purchase_row(merchant_id, purchase_id)
        if existing is not None:
            captured = self._asset_members(merchant_id, purchase_id)
            expected = tuple((asset.asset_id, asset.artifact_sha256) for asset in assets)
            if any(getattr(existing, key) != value for key, value in immutable.items()) or (
                captured != expected
            ):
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
                state=PurchaseAccessState.AWAITING_PAYMENT,
                access_generation=0,
                session_generation=0,
                recovery_count=0,
                created_at=now,
                updated_at=now,
            )
        )
        self._db.add_all(
            [
                CommercePurchaseAssetRecord(
                    merchant_id=merchant_id,
                    purchase_id=purchase_id,
                    asset_id=asset.asset_id,
                    asset_sha256=asset.artifact_sha256,
                    created_at=now,
                )
                for asset in assets
            ]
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
        """Match and encrypt the signed-event payer before PII-minimised journaling."""
        row = self._order_purchase(merchant_id, event.order_id)
        if row is None or event.event_type != "order.paid":
            return
        if not event.customer_email:
            raise CommerceTransitionError("paid purchase has no payer email")
        payer_digest = self._email_digest(event.customer_email)
        if row.payer_verified_at is not None:
            established = row.payer_email_digest or row.email_digest
            if not hmac.compare_digest(established, payer_digest):
                raise CommerceTransitionError("provider payer email changed after verification")
            return
        row.payer_email_digest = payer_digest
        row.email_ciphertext = self._seal(event.customer_email)
        row.payer_verified_at = self._utc(event.occurred_at)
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
        if row.state in {
            PurchaseAccessState.EXPIRED,
            PurchaseAccessState.REFUNDED,
            PurchaseAccessState.REVOKED,
        }:
            raise CommerceTransitionError("inactive purchase cannot be reactivated")
        now = self._utcnow()
        activated_at = row.activated_at or self._utc(event.occurred_at)
        row.activated_at = activated_at
        access_ends = purchase_access_ends(activated_at)
        if access_ends <= now:
            self._expire(row, now)
            return
        if row.state != PurchaseAccessState.ACTIVE or row.access_token_digest is None:
            row.state = PurchaseAccessState.ACTIVE
            row.access_generation += 1
            token = self._access_token(row)
            row.access_token_digest = self._token_digest(token)
            row.access_expires_at = min(now + ACCESS_LIFETIME, access_ends)
            row.updated_at = now
            self._commit("purchase activation conflicts")
        self._queue_access(row)

    def revoke_from_refund(self, merchant_id: str, event: ProviderEvent) -> None:
        """Revoke every passwordless bearer after a verified full refund."""
        row = self._order_purchase(merchant_id, event.order_id)
        if row is None:
            return
        self._clear_access(row, PurchaseAccessState.REFUNDED, self._utcnow())
        self._commit("purchase refund revocation conflicts")

    def recover(self, merchant_id: str, email: str) -> PurchaseRecoveryAccepted:
        """Reissue active links without revealing whether the email has a purchase."""
        now = self._utcnow()
        email_digest = self._email_digest(email)
        with self._db.no_autoflush:
            rows = (
                self._db.query(CommercePurchaseAccessRecord)
                .filter(
                    CommercePurchaseAccessRecord.merchant_id == merchant_id,
                    or_(
                        CommercePurchaseAccessRecord.payer_email_digest == email_digest,
                        and_(
                            CommercePurchaseAccessRecord.payer_email_digest.is_(None),
                            CommercePurchaseAccessRecord.email_digest == email_digest,
                        ),
                    ),
                    CommercePurchaseAccessRecord.state == PurchaseAccessState.ACTIVE,
                )
                .order_by(CommercePurchaseAccessRecord.created_at)
                .all()
            )
        queued: list[CommercePurchaseAccessRecord] = []
        expired = False
        for row in rows:
            if row.activated_at is None:
                self._clear_access(row, PurchaseAccessState.REVOKED, now)
                expired = True
                continue
            if self._expire_if_needed(row, now):
                expired = True
                continue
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
            row.access_expires_at = min(
                now + ACCESS_LIFETIME,
                purchase_access_ends(row.activated_at),
            )
            row.updated_at = now
            queued.append(row)
        if queued or expired:
            self._commit("purchase recovery conflicts")
            for row in queued:
                self._queue_access(row)
        return PurchaseRecoveryAccepted()

    def exchange(self, merchant_id: str, token: str) -> PurchaseSession:
        """Consume one emailed token and issue a short passwordless vault session."""
        row = self._row_by_token(merchant_id, "access_token_digest", token)
        now = self._utcnow()
        access_ends = self._require_live_access(row, now)
        if row.access_expires_at is None or self._utc(row.access_expires_at) <= now:
            raise PurchaseAccessGone("purchase access link has expired")
        row.access_token_digest = None
        row.access_expires_at = None
        row.session_generation += 1
        session_token = self._session_token(row)
        row.session_token_digest = self._token_digest(session_token)
        row.session_expires_at = min(now + SESSION_LIFETIME, access_ends)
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
        now = self._utcnow()
        access_ends = self._require_live_access(row, now)
        asset = next((item for item in self._assets(row) if item.asset_id == asset_id), None)
        if asset is None:
            raise PurchaseAccessNotFound("purchased asset not found")
        try:
            if self._files is not None:
                authorization = self._files.authorize(
                    merchant_id,
                    row.purchase_id,
                    asset,
                    now=now,
                    access_expires_at=access_ends,
                )
                return PurchaseDownloadAuthorization(
                    asset=asset,
                    download_url=authorization.url,
                    expires_at=authorization.expires_at,
                )
            if self._objects is not None:
                object_authorization = self._objects.authorize(
                    asset,
                    now=now,
                    access_expires_at=access_ends,
                )
                # The object store does not report the transfer, so its address counts as the start.
                if asset.first_download_at is None:
                    self._record_first_download(row, asset.asset_id)
                return PurchaseDownloadAuthorization(
                    asset=asset,
                    download_url=object_authorization.url,
                    expires_at=object_authorization.expires_at,
                )
        except ProtectedFileGone as exc:
            raise PurchaseAccessGone(str(exc)) from exc
        except (ProtectedFileError, ObjectStorageError) as exc:
            raise PurchaseAccessUnavailable(str(exc)) from exc
        raise PurchaseAccessUnavailable("private purchase delivery is not configured")

    def open_file_download(
        self,
        merchant_id: str,
        token: str,
        range_header: str | None,
    ) -> ProtectedFileSlice:
        """Authenticate a signed guest ticket and open its exact protected interval."""
        if self._files is None:
            raise PurchaseAccessUnavailable("protected file delivery is not configured")
        try:
            ticket = self._files.inspect(token, now=self._utcnow())
            if ticket.merchant_id != merchant_id:
                raise ProtectedFileNotFound("protected file ticket not found")
            row = self._required_purchase(merchant_id, ticket.purchase_id)
            self._require_live_access(row, self._utcnow())
            entitlement = self._entitlement(merchant_id, row.order_id)
            if entitlement.state not in {
                EntitlementState.PENDING_CLAIM,
                EntitlementState.ACTIVE,
            }:
                raise PurchaseAccessGone("purchase entitlement is no longer active")
            asset = next(
                (item for item in self._assets(row) if item.asset_id == ticket.asset_id),
                None,
            )
            if asset is None:
                raise ProtectedFileNotFound("protected file ticket not found")
            opened = self._files.open(ticket, asset, range_header)
        except ProtectedFileNotFound as exc:
            raise PurchaseAccessNotFound(str(exc)) from exc
        except ProtectedFileGone as exc:
            raise PurchaseAccessGone(str(exc)) from exc
        except ProtectedFileRangeError as exc:
            raise PurchaseAccessRangeError(str(exc)) from exc
        except ProtectedFileUnavailable as exc:
            raise PurchaseAccessUnavailable(str(exc)) from exc
        if asset.first_download_at is None:
            self._record_first_download(row, asset.asset_id)
        return opened

    def iter_file_bytes(self, item: ProtectedFileSlice) -> Iterator[bytes]:
        """Stream one protected interval without materialising a paid asset."""
        if self._files is None:
            raise PurchaseAccessUnavailable("protected file delivery is not configured")
        return self._files.iter_bytes(item)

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
        """Require a valid session token, live access window and current entitlement."""
        row = self._row_by_token(merchant_id, "session_token_digest", session_token)
        now = self._utcnow()
        self._require_live_access(row, now)
        if row.session_expires_at is None or self._utc(row.session_expires_at) <= now:
            raise PurchaseAccessGone("purchase session has expired")
        entitlement = self._entitlement(merchant_id, row.order_id)
        if entitlement.state not in {EntitlementState.PENDING_CLAIM, EntitlementState.ACTIVE}:
            raise PurchaseAccessGone("purchase entitlement is no longer active")
        return row

    def _session(self, row: CommercePurchaseAccessRecord, token: str) -> PurchaseSession:
        """Build the purchase session from its access record, entitlement and expiry."""
        entitlement = self._entitlement(row.merchant_id, row.order_id)
        return PurchaseSession(
            purchase_id=row.purchase_id,
            order_id=row.order_id,
            programme_id=entitlement.programme_id,
            programme_version=entitlement.programme_version,
            assets=self._assets(row),
            session_token=token,
            expires_at=self._utc(cast(datetime, row.session_expires_at)),
        )

    def _assets(self, row: CommercePurchaseAccessRecord) -> tuple[PurchasedFile, ...]:
        """Check purchased asset identities and digests against the entitled programme version."""
        members = (
            self._db.query(CommercePurchaseAssetRecord)
            .filter(
                CommercePurchaseAssetRecord.merchant_id == row.merchant_id,
                CommercePurchaseAssetRecord.purchase_id == row.purchase_id,
            )
            .order_by(CommercePurchaseAssetRecord.asset_id)
            .all()
        )
        if not members:
            raise PurchaseAccessUnavailable("purchased asset set is unavailable")
        asset_rows = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == row.merchant_id,
                ProgrammeAssetRecord.asset_id.in_([member.asset_id for member in members]),
            )
            .order_by(ProgrammeAssetRecord.asset_id)
            .all()
        )
        if len(asset_rows) != len(members):
            raise PurchaseAccessUnavailable("purchased asset metadata is unavailable")
        entitlement = self._entitlement(row.merchant_id, row.order_id)
        assets = tuple(ProgrammeAsset.model_validate_json(asset.asset_json) for asset in asset_rows)
        if any(
            asset.asset_id != member.asset_id
            or asset.artifact_sha256 != member.asset_sha256
            or asset.programme_id != entitlement.programme_id
            or asset.version != entitlement.programme_version
            or asset.byte_length < 1
            for asset, member in zip(assets, members, strict=True)
        ):
            raise PurchaseAccessUnavailable("purchased asset metadata has drifted")
        return tuple(
            PurchasedFile(
                asset_id=asset.asset_id,
                artifact_sha256=asset.artifact_sha256,
                byte_length=asset.byte_length,
                media_type=asset.media_type,
                first_download_at=(
                    None
                    if member.first_download_at is None
                    else self._utc(member.first_download_at)
                ),
            )
            for asset, member in zip(assets, members, strict=True)
        )

    def _record_first_download(self, row: CommercePurchaseAccessRecord, asset_id: str) -> None:
        """Store when a file first leaves the server; later requests keep that time.

        The refund rules of the terms of sale depend on it, so it is written before the first
        byte: a file whose record cannot be written is not sent.
        """
        now = self._utcnow()
        self._db.query(CommercePurchaseAssetRecord).filter(
            CommercePurchaseAssetRecord.merchant_id == row.merchant_id,
            CommercePurchaseAssetRecord.purchase_id == row.purchase_id,
            CommercePurchaseAssetRecord.asset_id == asset_id,
            CommercePurchaseAssetRecord.first_download_at.is_(None),
        ).update({"first_download_at": now})
        self._commit("purchase download record conflicts")

    def _asset_members(self, merchant_id: str, purchase_id: str) -> tuple[tuple[str, str], ...]:
        """List the purchase’s asset IDs and recorded digests in asset order."""
        rows = (
            self._db.query(CommercePurchaseAssetRecord)
            .filter(
                CommercePurchaseAssetRecord.merchant_id == merchant_id,
                CommercePurchaseAssetRecord.purchase_id == purchase_id,
            )
            .order_by(CommercePurchaseAssetRecord.asset_id)
            .all()
        )
        return tuple((row.asset_id, row.asset_sha256) for row in rows)

    def _entitlement(self, merchant_id: str, order_id: str) -> Entitlement:
        """Load the entitlement snapshot for the merchant’s order."""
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
        """Queue a passwordless access email once per purchase and access generation."""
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
        """Look up a purchase by merchant and purchase ID."""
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
        """Require a purchase matching the merchant and purchase ID."""
        row = self._purchase_row(merchant_id, purchase_id)
        if row is None:
            raise PurchaseAccessNotFound("purchase not found")
        return row

    def _order_purchase(
        self, merchant_id: str, order_id: str
    ) -> CommercePurchaseAccessRecord | None:
        """Find the merchant’s purchase record for an order, if present."""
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
        """Look up the merchant’s access record using a digest of the supplied token."""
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
        """Derive the access token for the purchase’s current access generation."""
        return self._derive("access", row.merchant_id, row.purchase_id, str(row.access_generation))

    def _session_token(self, row: CommercePurchaseAccessRecord) -> str:
        """Derive the session token for the purchase’s current session generation."""
        return self._derive(
            "session", row.merchant_id, row.purchase_id, str(row.session_generation)
        )

    def _email_digest(self, email: str) -> str:
        """Compute a keyed digest of the email address for purchase lookup."""
        return hmac.new(self._key, b"email\0" + email.encode(), hashlib.sha256).hexdigest()

    def _require_live_access(self, row: CommercePurchaseAccessRecord, now: datetime) -> datetime:
        """Require active purchase access and return the end of its access window."""
        if row.state != PurchaseAccessState.ACTIVE:
            raise PurchaseAccessGone("purchase access is no longer active")
        if row.activated_at is None:
            self._clear_access(row, PurchaseAccessState.REVOKED, now)
            self._commit("purchase access without activation timestamp")
            raise PurchaseAccessUnavailable("purchase activation timestamp is unavailable")
        if self._expire_if_needed(row, now):
            self._commit("purchase access expiry conflicts")
            raise PurchaseAccessWindowExpired("purchase access window has expired")
        return purchase_access_ends(row.activated_at)

    def _expire_if_needed(self, row: CommercePurchaseAccessRecord, now: datetime) -> bool:
        """Clear expired access and report whether the purchase has reached its deadline."""
        if row.activated_at is None or purchase_access_ends(row.activated_at) > now:
            return False
        self._clear_access(row, PurchaseAccessState.EXPIRED, now)
        return True

    @staticmethod
    def _clear_access(
        row: CommercePurchaseAccessRecord,
        state: PurchaseAccessState,
        now: datetime,
    ) -> None:
        """Change the purchase state and clear access and session credentials and deadlines."""
        row.state = state
        row.access_token_digest = None
        row.access_expires_at = None
        row.session_token_digest = None
        row.session_expires_at = None
        row.updated_at = now

    def _expire(self, row: CommercePurchaseAccessRecord, now: datetime) -> None:
        """Persist purchase expiry and invalidate both access and session credentials."""
        self._clear_access(row, PurchaseAccessState.EXPIRED, now)
        self._commit("purchase access expiry conflicts")

    @staticmethod
    def _token_digest(token: str) -> str:
        """Compute the SHA-256 digest used to look up a purchase token."""
        return hashlib.sha256(token.encode()).hexdigest()

    def _derive(self, purpose: str, *values: str) -> str:
        """Derive a URL-safe token from the purpose and ordered identity components."""
        payload = "\0".join((purpose, *values)).encode()
        digest = hmac.new(self._key, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    def _seal(self, value: str) -> str:
        """Encrypt the purchase email with a fresh nonce and encode the sealed value."""
        nonce = os.urandom(12)
        key = hashlib.sha256(self._key + b"purchase-email-claim-aesgcm-v1").digest()
        ciphertext = AESGCM(key).encrypt(nonce, value.encode(), _SEAL_AAD)
        return _SEAL_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode()

    def _unseal(self, value: str) -> str:
        """Check the seal format and authenticate the email before returning its plaintext."""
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
        """Commit purchase changes and roll back integrity failures as access conflicts."""
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise PurchaseAccessConflict(message) from exc

    def _utcnow(self) -> datetime:
        """Read the purchase clock and convert its output to UTC."""
        return self._utc(self._now())

    @staticmethod
    def _utc(value: datetime) -> datetime:
        """Interpret naive purchase timestamps as UTC and convert aware values to UTC."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
