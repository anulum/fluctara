# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery
"""Digest-bound asset delivery, range recovery, and purchase export custody."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.commerce.purchase_policy import purchase_access_ends
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.commerce import (
    DownloadGrantCreate,
    DownloadGrantRedeem,
    Entitlement,
    EntitlementState,
)
from fluctara.contracts.commerce_delivery import (
    AssetPassport,
    ByteRange,
    DeliveryState,
    DeliveryTicket,
    DeliveryTicketCreate,
    DeliveryTicketIssued,
    PurchaseExport,
    PurchaseExportEnvelope,
)
from fluctara.contracts.programme_catalogue import ProgrammeAsset
from fluctara.db.models import (
    CommerceDeliveryRecord,
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    ProgrammeAssetRecord,
)

TICKET_LIFETIME = timedelta(minutes=15)
MAX_DELIVERY_REQUESTS = 64
CHUNK_SIZE = 256 * 1024
_RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")


class DeliveryError(RuntimeError):
    """Base error for the secure delivery boundary."""


class DeliveryNotFoundError(DeliveryError):
    """An account-scoped delivery object was unavailable."""


class DeliveryConflictError(DeliveryError):
    """A delivery identity, digest, or optimistic revision conflicted."""


class DeliveryGoneError(DeliveryError):
    """A completed, expired, revoked, or exhausted ticket cannot be reused."""


class DeliveryRangeError(DeliveryError):
    """A requested HTTP byte range was malformed or unsatisfiable."""


class DeliveryUnavailableError(DeliveryError):
    """The configured immutable asset bytes are unavailable or corrupt."""


@dataclass(frozen=True)
class DeliverySlice:
    """Prepared immutable file interval and response metadata."""

    merchant_id: str
    delivery_id: str
    path: Path
    start: int
    end: int
    total: int
    media_type: str
    filename: str
    artifact_sha256: str

    @property
    def length(self) -> int:
        """Return the inclusive interval length."""
        return self.end - self.start + 1


class CommerceDelivery:
    """Extend bounded commerce grants into authenticated digest-bound bytes."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        store: CommerceStore,
        token_key: bytes,
        asset_root: Path | None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Deliver from ``asset_root`` against grants in ``store``, signing with ``token_key``.

        ``now`` replaces the UTC clock in tests.

        Parameters
        ----------
        db : Session
            Database session used for persistence.
        store : CommerceStore
            Persistence service for the account's records.
        token_key : bytes
            Key used to sign or verify access tokens.
        asset_root : Path | None
            Root directory of purchased assets.
        now : Callable[[], datetime] | None
            Clock or reference time for the operation.

        Raises
        ------
        ValueError
            When ``token_key`` is shorter than 32 bytes.
        """
        if len(token_key) < 32:
            raise ValueError("delivery token key must contain at least 32 bytes")
        self._db = db
        self._store = store
        self._token_key = token_key
        self._asset_root = asset_root
        self._now = now or (lambda: datetime.now(UTC))

    def list_assets(
        self, merchant_id: str, user_id: str, entitlement_id: str
    ) -> tuple[AssetPassport, ...]:
        """List immutable passports available to one active account entitlement."""
        entitlement = self._entitlement(merchant_id, user_id, entitlement_id)
        rows = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.programme_id == entitlement.programme_id,
                ProgrammeAssetRecord.version == entitlement.programme_version,
            )
            .order_by(ProgrammeAssetRecord.asset_id)
            .all()
        )
        return tuple(self._passport(row) for row in rows)

    def issue_ticket(
        self,
        merchant_id: str,
        user_id: str,
        request: DeliveryTicketCreate,
    ) -> DeliveryTicketIssued:
        """Issue or replay one short-lived ticket after consuming a bounded grant."""
        identity = hashlib.sha256(
            (
                f"{merchant_id}\0{user_id}\0{request.entitlement_id}\0"
                f"{request.asset_id}\0{request.idempotency_key}"
            ).encode()
        ).hexdigest()[:32]
        delivery_id = f"delivery-{identity}"
        token = self._token(merchant_id, user_id, identity)
        with self._lock(delivery_id):
            existing = self._ticket_row(merchant_id, delivery_id)
            if existing is not None:
                ticket = DeliveryTicket.model_validate_json(existing.snapshot_json)
                if (
                    existing.subject_user_id != user_id
                    or existing.entitlement_id != request.entitlement_id
                    or existing.asset_id != request.asset_id
                    or not hmac.compare_digest(existing.token_sha256, self._digest(token))
                ):
                    raise DeliveryConflictError("delivery idempotency identity conflicts")
                return self._issued(ticket, token)

            entitlement = self._entitlement(merchant_id, user_id, request.entitlement_id)
            asset_row = self._asset_row(
                merchant_id,
                entitlement.programme_id,
                entitlement.programme_version,
                request.asset_id,
            )
            passport = self._passport(asset_row)
            self._verified_path(passport)
            now = self._utcnow()
            expires_at = now + TICKET_LIFETIME
            grant = self._store.issue_download_grant(
                merchant_id,
                user_id,
                DownloadGrantCreate(
                    idempotency_key=f"delivery-grant-{identity}",
                    entitlement_id=request.entitlement_id,
                    asset_ids=(request.asset_id,),
                    expires_at=expires_at,
                    max_uses=1,
                ),
            )
            self._store.redeem_download_grant(
                merchant_id,
                user_id,
                DownloadGrantRedeem(
                    idempotency_key=f"delivery-redeem-{identity}",
                    secret=grant.secret,
                ),
            )
            ticket = DeliveryTicket(
                delivery_id=delivery_id,
                entitlement_id=request.entitlement_id,
                asset=passport,
                state=DeliveryState.ACTIVE,
                request_count=0,
                served_ranges=(),
                expires_at=expires_at,
                created_at=now,
                updated_at=now,
            )
            self._db.add(
                CommerceDeliveryRecord(
                    merchant_id=merchant_id,
                    delivery_id=delivery_id,
                    entitlement_id=request.entitlement_id,
                    subject_user_id=user_id,
                    asset_id=request.asset_id,
                    token_sha256=self._digest(token),
                    asset_sha256=passport.artifact_sha256,
                    state=DeliveryState.ACTIVE,
                    request_count=0,
                    snapshot_json=ticket.model_dump_json(),
                    revision=1,
                    expires_at=expires_at,
                    created_at=now,
                    updated_at=now,
                )
            )
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise DeliveryConflictError("delivery identity already exists") from exc
            return self._issued(ticket, token)

    def open_download(
        self,
        merchant_id: str,
        user_id: str,
        delivery_id: str,
        token: str,
        range_header: str | None,
    ) -> DeliverySlice:
        """Validate and reserve one authenticated byte-range request."""
        with self._lock(delivery_id):
            row = self._ticket_row(merchant_id, delivery_id)
            if (
                row is None
                or row.subject_user_id != user_id
                or not hmac.compare_digest(row.token_sha256, self._digest(token))
            ):
                raise DeliveryNotFoundError("delivery not found")
            ticket = DeliveryTicket.model_validate_json(row.snapshot_json)
            now = self._utcnow()
            if ticket.expires_at <= now:
                self._set_terminal(row, ticket, DeliveryState.EXPIRED, now)
                raise DeliveryGoneError("delivery ticket expired")
            if ticket.state is not DeliveryState.ACTIVE:
                raise DeliveryGoneError("delivery ticket is not active")
            self._entitlement(merchant_id, user_id, ticket.entitlement_id)
            if ticket.request_count >= MAX_DELIVERY_REQUESTS:
                self._set_terminal(row, ticket, DeliveryState.REVOKED, now)
                raise DeliveryGoneError("delivery request limit reached")
            path = self._verified_path(ticket.asset)
            start, end = self._range(range_header, ticket.asset.byte_length)
            requested = ByteRange(start=start, end=end)
            if any(item.start <= start and item.end >= end for item in ticket.served_ranges):
                raise DeliveryConflictError("delivery byte range was already completed")
            ticket = ticket.model_copy(
                update={"request_count": ticket.request_count + 1, "updated_at": now}
            )
            changed = (
                self._db.query(CommerceDeliveryRecord)
                .filter(
                    CommerceDeliveryRecord.row_id == row.row_id,
                    CommerceDeliveryRecord.revision == row.revision,
                )
                .update(
                    {
                        "request_count": ticket.request_count,
                        "snapshot_json": ticket.model_dump_json(),
                        "revision": row.revision + 1,
                        "updated_at": now,
                    },
                    synchronize_session=False,
                )
            )
            if changed != 1:
                self._db.rollback()
                raise DeliveryConflictError("delivery request raced another request")
            self._db.commit()
            return DeliverySlice(
                merchant_id=merchant_id,
                delivery_id=delivery_id,
                path=path,
                start=requested.start,
                end=requested.end,
                total=ticket.asset.byte_length,
                media_type=ticket.asset.media_type,
                filename=f"{ticket.asset.asset_id}{self._extension(ticket.asset.media_type)}",
                artifact_sha256=ticket.asset.artifact_sha256,
            )

    def iter_bytes(self, delivery: DeliverySlice) -> Iterator[bytes]:
        """Yield one reserved range and record it only after all bytes were read."""
        remaining = delivery.length
        with delivery.path.open("rb") as handle:
            handle.seek(delivery.start)
            while remaining:
                chunk = handle.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise DeliveryUnavailableError("asset ended before its catalogued length")
                remaining -= len(chunk)
                yield chunk
        self._complete_range(
            delivery.merchant_id,
            delivery.delivery_id,
            delivery.start,
            delivery.end,
        )

    def purchase_export(self, merchant_id: str, user_id: str) -> PurchaseExportEnvelope:
        """Return provider-independent order history and immutable asset passports."""
        orders = self._store.list_orders(merchant_id, user_id)
        passports: dict[str, AssetPassport] = {}
        for view in orders:
            for entitlement in view.entitlements:
                if entitlement.subject_user_id != user_id:
                    continue
                rows = (
                    self._db.query(ProgrammeAssetRecord)
                    .filter(
                        ProgrammeAssetRecord.owner_id == merchant_id,
                        ProgrammeAssetRecord.programme_id == entitlement.programme_id,
                        ProgrammeAssetRecord.version == entitlement.programme_version,
                    )
                    .all()
                )
                for row in rows:
                    passports[row.asset_id] = self._passport(row)
        payload = PurchaseExport(
            subject_user_id=user_id,
            exported_at=self._utcnow(),
            orders=orders,
            assets=tuple(passports[key] for key in sorted(passports)),
        )
        canonical = json.dumps(
            payload.model_dump(mode="json", by_alias=True),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        return PurchaseExportEnvelope(
            export=payload,
            export_sha256=hashlib.sha256(canonical).hexdigest(),
        )

    def _complete_range(self, merchant_id: str, delivery_id: str, start: int, end: int) -> None:
        """Merge served byte ranges and mark the active ticket complete on full delivery."""
        with self._lock(delivery_id):
            row = (
                self._db.query(CommerceDeliveryRecord)
                .filter(
                    CommerceDeliveryRecord.merchant_id == merchant_id,
                    CommerceDeliveryRecord.delivery_id == delivery_id,
                )
                .one()
            )
            ticket = DeliveryTicket.model_validate_json(row.snapshot_json)
            if ticket.state is not DeliveryState.ACTIVE:
                return
            ranges = self._merge_ranges((*ticket.served_ranges, ByteRange(start=start, end=end)))
            now = self._utcnow()
            completed = (
                len(ranges) == 1
                and ranges[0].start == 0
                and ranges[0].end == ticket.asset.byte_length - 1
            )
            state = DeliveryState.COMPLETED if completed else DeliveryState.ACTIVE
            ticket = ticket.model_copy(
                update={
                    "served_ranges": ranges,
                    "state": state,
                    "updated_at": now,
                    "completed_at": now if completed else None,
                }
            )
            row.snapshot_json = ticket.model_dump_json()
            row.state = state
            row.revision += 1
            row.updated_at = now
            row.completed_at = now if completed else None
            self._db.commit()

    def _entitlement(self, merchant_id: str, user_id: str, entitlement_id: str) -> Entitlement:
        """Require an active entitlement of the requesting user whose access has not ended.

        A purchase on the public pages is sold with access for ninety days. Claiming it into an
        account keeps that end.
        """
        row = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.entitlement_id == entitlement_id,
                CommerceEntitlementRecord.subject_user_id == user_id,
            )
            .first()
        )
        if row is None:
            raise DeliveryNotFoundError("entitlement not found")
        entitlement = Entitlement.model_validate_json(row.snapshot_json)
        if entitlement.state is not EntitlementState.ACTIVE:
            raise DeliveryGoneError("entitlement is not active")
        activated_at = (
            self._db.query(CommercePurchaseAccessRecord.activated_at)
            .filter(
                CommercePurchaseAccessRecord.merchant_id == merchant_id,
                CommercePurchaseAccessRecord.order_id == entitlement.order_id,
            )
            .scalar()
        )
        if activated_at is not None and purchase_access_ends(activated_at) <= self._utcnow():
            raise DeliveryGoneError("purchase access window has expired")
        return entitlement

    def _asset_row(
        self,
        merchant_id: str,
        programme_id: str,
        version: str,
        asset_id: str,
    ) -> ProgrammeAssetRecord:
        """Find the merchant’s programme asset or report that it is missing."""
        row = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.programme_id == programme_id,
                ProgrammeAssetRecord.version == version,
                ProgrammeAssetRecord.asset_id == asset_id,
            )
            .first()
        )
        if row is None:
            raise DeliveryNotFoundError("programme asset not found")
        return row

    def _verified_path(self, asset: AssetPassport) -> Path:
        """Resolve the paid asset under the configured root and check its content digest."""
        if self._asset_root is None:
            raise DeliveryUnavailableError("paid asset custody is not configured")
        root = self._asset_root
        path = (root / asset.artifact_sha256[:2] / asset.artifact_sha256).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise DeliveryUnavailableError("catalogued asset bytes are unavailable")
        if path.stat().st_size != asset.byte_length:
            raise DeliveryUnavailableError("catalogued asset byte length does not match custody")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                digest.update(chunk)
        if not hmac.compare_digest(digest.hexdigest(), asset.artifact_sha256):
            raise DeliveryUnavailableError("catalogued asset digest does not match custody")
        return path

    def _passport(self, row: ProgrammeAssetRecord) -> AssetPassport:
        """Extract the asset identity, encoding and delivery metadata from the stored snapshot."""
        asset = ProgrammeAsset.model_validate_json(row.asset_json)
        return AssetPassport(
            asset_id=asset.asset_id,
            programme_id=asset.programme_id,
            programme_version=asset.version,
            role=asset.role.value,
            artifact_sha256=asset.artifact_sha256,
            media_type=asset.media_type,
            byte_length=asset.byte_length,
            codec=asset.codec,
            locale=asset.locale,
        )

    def _ticket_row(self, merchant_id: str, delivery_id: str) -> CommerceDeliveryRecord | None:
        """Look up a delivery ticket by merchant and delivery ID."""
        return (
            self._db.query(CommerceDeliveryRecord)
            .filter(
                CommerceDeliveryRecord.merchant_id == merchant_id,
                CommerceDeliveryRecord.delivery_id == delivery_id,
            )
            .first()
        )

    def _set_terminal(
        self,
        row: CommerceDeliveryRecord,
        ticket: DeliveryTicket,
        state: DeliveryState,
        now: datetime,
    ) -> None:
        """Persist the terminal ticket state with an updated timestamp and revision."""
        ticket = ticket.model_copy(update={"state": state, "updated_at": now})
        row.snapshot_json = ticket.model_dump_json()
        row.state = state
        row.revision += 1
        row.updated_at = now
        self._db.commit()

    def _token(self, merchant_id: str, user_id: str, identity: str) -> str:
        """Derive a URL-safe delivery token bound to the merchant, user and delivery identity."""
        digest = hmac.new(
            self._token_key,
            f"delivery\0{merchant_id}\0{user_id}\0{identity}".encode(),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest).decode().rstrip("=")

    @staticmethod
    def _digest(token: str) -> str:
        """Compute the SHA-256 digest of the encoded delivery token."""
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def _issued(ticket: DeliveryTicket, token: str) -> DeliveryTicketIssued:
        """Combine the ticket, token and download path in the issue response."""
        return DeliveryTicketIssued(
            ticket=ticket,
            token=token,
            download_path=f"/api/v1/order-delivery/{ticket.delivery_id}",
        )

    @staticmethod
    def _range(value: str | None, total: int) -> tuple[int, int]:
        """Parse one inclusive byte range or select the entire asset when the header is absent."""
        if value is None:
            return 0, total - 1
        match = _RANGE_PATTERN.fullmatch(value.strip())
        if match is None or not any(match.groups()):
            raise DeliveryRangeError("invalid single byte range")
        start_raw, end_raw = match.groups()
        if not start_raw:
            length = int(end_raw)
            if length <= 0:
                raise DeliveryRangeError("invalid suffix byte range")
            return max(0, total - length), total - 1
        start = int(start_raw)
        if start >= total:
            raise DeliveryRangeError("byte range starts beyond the asset")
        end = total - 1 if not end_raw else min(int(end_raw), total - 1)
        if end < start:
            raise DeliveryRangeError("byte range end precedes start")
        return start, end

    @staticmethod
    def _merge_ranges(values: tuple[ByteRange, ...]) -> tuple[ByteRange, ...]:
        """Coalesce overlapping and adjacent byte ranges in ascending order."""
        merged: list[ByteRange] = []
        for item in sorted(values, key=lambda value: (value.start, value.end)):
            if not merged or item.start > merged[-1].end + 1:
                merged.append(item)
            else:
                merged[-1] = ByteRange(
                    start=merged[-1].start,
                    end=max(merged[-1].end, item.end),
                )
        return tuple(merged)

    @staticmethod
    def _extension(media_type: str) -> str:
        """Choose a download suffix for the media type and fall back to a binary extension."""
        return {
            "audio/flac": ".flac",
            "audio/mpeg": ".mp3",
            "audio/wav": ".wav",
            "application/zip": ".zip",
            "application/json": ".json",
        }.get(media_type, ".bin")

    def _lock(self, identity: str) -> threading.RLock:
        """Select the shared lock for a delivery identity."""
        return self._locks[hash(identity) % self._LOCK_COUNT]

    def _utcnow(self) -> datetime:
        """Read the delivery clock in UTC, treating naive readings as UTC."""
        value = self._now()
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
