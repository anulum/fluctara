# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Grants
"""Entitlement revocation and bounded download-grant custody."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from fluctara.contracts.commerce import (
    DownloadGrant,
    DownloadGrantCreate,
    DownloadGrantIssued,
    DownloadGrantRedeem,
    DownloadGrantRedemption,
    Entitlement,
    EntitlementRevoke,
    EntitlementState,
    GiftState,
    GrantState,
    Order,
    OrderState,
    OrderView,
)
from fluctara.db.models import CommerceDownloadGrantRecord, ProgrammeAssetRecord

from .persistence import (
    CommerceNotFoundError,
    CommercePersistence,
    CommerceTransitionError,
)


class CommerceGrantStore(CommercePersistence):
    """Serialised entitlement revocation and least-privilege grant operations."""

    def revoke_entitlement(
        self,
        merchant_id: str,
        actor_id: str,
        entitlement_id: str,
        request: EntitlementRevoke,
    ) -> OrderView:
        """Revoke one-time access and its grants without touching subscriptions."""
        action = f"entitlement.revoke:{entitlement_id}"
        replay = self._replay(merchant_id, request.idempotency_key, action, request, OrderView)
        if replay is not None:
            return replay
        entitlement = Entitlement.model_validate_json(
            self._entitlement_row(merchant_id, entitlement_id).snapshot_json
        )
        with self._change(merchant_id, entitlement.order_id):
            return self._revoke_entitlement_locked(merchant_id, actor_id, entitlement_id, request)

    def _revoke_entitlement_locked(
        self,
        merchant_id: str,
        actor_id: str,
        entitlement_id: str,
        request: EntitlementRevoke,
    ) -> OrderView:
        """Execute one serialised entitlement revocation."""
        action = f"entitlement.revoke:{entitlement_id}"
        replay = self._replay(merchant_id, request.idempotency_key, action, request, OrderView)
        if replay is not None:
            return replay
        row = self._entitlement_row(merchant_id, entitlement_id)
        entitlement = Entitlement.model_validate_json(row.snapshot_json)
        if entitlement.state in {EntitlementState.REVOKED, EntitlementState.REFUNDED}:
            raise CommerceTransitionError("entitlement is already terminal")
        now = self._now()
        entitlement = entitlement.model_copy(
            update={
                "state": EntitlementState.REVOKED,
                "revision": entitlement.revision + 1,
                "updated_at": now,
            }
        )
        self._save_entitlement(row, entitlement, now)
        self._revoke_grants(merchant_id, entitlement_id, now)
        order_row = self._order_row(merchant_id, entitlement.order_id)
        order = Order.model_validate_json(order_row.snapshot_json)
        order_row.claim_secret_sha256 = None
        gift_state = (
            GiftState.REVOKED if order.gift_state is not GiftState.NOT_GIFT else order.gift_state
        )
        self._save_order(
            order_row,
            order.model_copy(update={"state": OrderState.CANCELLED, "gift_state": gift_state}),
            now,
        )
        self._audit(
            merchant_id, actor_id, "entitlement.revoke", order.order_id, request.reason_code
        )
        self._flush("entitlement revocation conflict")
        view = self._view(merchant_id, order.order_id)
        self._remember(merchant_id, request.idempotency_key, action, request, view)
        self._commit("entitlement revocation conflict")
        return view

    def issue_download_grant(
        self,
        merchant_id: str,
        user_id: str,
        request: DownloadGrantCreate,
    ) -> DownloadGrantIssued:
        """Issue a deterministic bearer secret for an exact active asset set."""
        action = f"download-grant.create:{request.entitlement_id}"
        replay_input = {"user_id": user_id, "request": request}
        replay = self._replay(
            merchant_id,
            request.idempotency_key,
            action,
            replay_input,
            DownloadGrant,
        )
        if replay is not None:
            secret = self._token("download-grant", merchant_id, request.idempotency_key)
            return DownloadGrantIssued(grant=replay, secret=secret)
        entitlement = Entitlement.model_validate_json(
            self._entitlement_row(merchant_id, request.entitlement_id).snapshot_json
        )
        with self._change(merchant_id, entitlement.order_id):
            return self._issue_download_grant_locked(merchant_id, user_id, request)

    def _issue_download_grant_locked(
        self,
        merchant_id: str,
        user_id: str,
        request: DownloadGrantCreate,
    ) -> DownloadGrantIssued:
        """Execute one serialised grant issuance."""
        action = f"download-grant.create:{request.entitlement_id}"
        replay_input = {"user_id": user_id, "request": request}
        secret = self._token("download-grant", merchant_id, request.idempotency_key)
        replay = self._replay(
            merchant_id, request.idempotency_key, action, replay_input, DownloadGrant
        )
        if replay is not None:
            return DownloadGrantIssued(grant=replay, secret=secret)
        entitlement_row = self._entitlement_row(merchant_id, request.entitlement_id)
        entitlement = Entitlement.model_validate_json(entitlement_row.snapshot_json)
        if entitlement.subject_user_id != user_id:
            raise CommerceNotFoundError("entitlement not found")
        if entitlement.state is not EntitlementState.ACTIVE:
            raise CommerceTransitionError("entitlement is not active")
        now = self._now()
        if request.expires_at <= now or request.expires_at > now + timedelta(days=7):
            raise CommerceTransitionError("download grant expiry must be within seven days")
        available_assets = {
            row.asset_id
            for row in self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.programme_id == entitlement.programme_id,
                ProgrammeAssetRecord.version == entitlement.programme_version,
            )
            .all()
        }
        if not set(request.asset_ids) <= available_assets:
            raise CommerceNotFoundError("programme asset not found")
        grant = DownloadGrant(
            grant_id=f"grant-{uuid.uuid4().hex}",
            entitlement_id=entitlement.entitlement_id,
            subject_user_id=user_id,
            asset_ids=request.asset_ids,
            secret_sha256=self._secret_digest(secret),
            state=GrantState.ACTIVE,
            max_uses=request.max_uses,
            used_count=0,
            expires_at=request.expires_at,
            created_at=now,
            updated_at=now,
        )
        self._db.add(
            CommerceDownloadGrantRecord(
                merchant_id=merchant_id,
                grant_id=grant.grant_id,
                entitlement_id=entitlement.entitlement_id,
                subject_user_id=user_id,
                secret_sha256=grant.secret_sha256,
                snapshot_json=grant.model_dump_json(),
                revision=1,
                created_at=now,
                updated_at=now,
            )
        )
        self._audit(
            merchant_id, user_id, "download-grant.create", entitlement.order_id, "grant.created"
        )
        self._remember(merchant_id, request.idempotency_key, action, replay_input, grant)
        self._commit("download grant or idempotency identity already exists")
        return DownloadGrantIssued(grant=grant, secret=secret)

    def redeem_download_grant(
        self,
        merchant_id: str,
        user_id: str,
        request: DownloadGrantRedeem,
    ) -> DownloadGrantRedemption:
        """Consume one allowed use and return identities, never asset bytes or URLs."""
        action = "download-grant.redeem"
        replay_input = {"user_id": user_id, "request": request}
        replay = self._replay(
            merchant_id,
            request.idempotency_key,
            action,
            replay_input,
            DownloadGrantRedemption,
        )
        if replay is not None:
            return replay
        digest = self._secret_digest(request.secret)
        order_id = self._grant_order_id(merchant_id, user_id, digest)
        with self._change(merchant_id, order_id):
            return self._redeem_download_grant_locked(merchant_id, user_id, request)

    def _redeem_download_grant_locked(
        self,
        merchant_id: str,
        user_id: str,
        request: DownloadGrantRedeem,
    ) -> DownloadGrantRedemption:
        """Execute one serialised grant redemption."""
        action = "download-grant.redeem"
        replay_input = {"user_id": user_id, "request": request}
        replay = self._replay(
            merchant_id,
            request.idempotency_key,
            action,
            replay_input,
            DownloadGrantRedemption,
        )
        if replay is not None:
            return replay
        digest = self._secret_digest(request.secret)
        row = (
            self._db.query(CommerceDownloadGrantRecord)
            .filter(
                CommerceDownloadGrantRecord.merchant_id == merchant_id,
                CommerceDownloadGrantRecord.secret_sha256 == digest,
                CommerceDownloadGrantRecord.subject_user_id == user_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("download grant not found")
        grant = DownloadGrant.model_validate_json(row.snapshot_json)
        entitlement_row = self._entitlement_row(merchant_id, grant.entitlement_id)
        entitlement = Entitlement.model_validate_json(entitlement_row.snapshot_json)
        if entitlement.subject_user_id != user_id:
            raise CommerceNotFoundError("download grant not found")
        if entitlement.state is not EntitlementState.ACTIVE:
            raise CommerceTransitionError("entitlement is not active")
        now = self._now()
        if grant.expires_at <= now:
            self._save_grant(row, grant.model_copy(update={"state": GrantState.EXPIRED}), now)
            self._audit(
                merchant_id,
                user_id,
                "download-grant.expire",
                entitlement.order_id,
                "grant.expired",
            )
            self._commit("download grant expiry conflict")
            raise CommerceTransitionError("download grant is expired")
        if grant.state is not GrantState.ACTIVE:
            raise CommerceTransitionError("download grant is not active")
        use_number = grant.used_count + 1
        state = GrantState.CONSUMED if use_number >= grant.max_uses else GrantState.ACTIVE
        updated = grant.model_copy(
            update={"used_count": use_number, "state": state, "updated_at": now}
        )
        self._save_grant(row, updated, now)
        result = DownloadGrantRedemption(
            grant_id=grant.grant_id,
            asset_ids=grant.asset_ids,
            use_number=use_number,
            remaining_uses=grant.max_uses - use_number,
            redeemed_at=now,
        )
        self._audit(
            merchant_id,
            user_id,
            "download-grant.redeem",
            entitlement.order_id,
            "grant.redeemed",
        )
        self._remember(merchant_id, request.idempotency_key, action, replay_input, result)
        self._commit("download grant redemption conflict")
        return result

    def _revoke_grants(self, merchant_id: str, entitlement_id: str, now: datetime) -> None:
        """Revoke applicable download grants for the merchant’s entitlement."""
        rows = (
            self._db.query(CommerceDownloadGrantRecord)
            .filter(
                CommerceDownloadGrantRecord.merchant_id == merchant_id,
                CommerceDownloadGrantRecord.entitlement_id == entitlement_id,
            )
            .all()
        )
        for row in rows:
            grant = DownloadGrant.model_validate_json(row.snapshot_json)
            if grant.state in {GrantState.ACTIVE, GrantState.EXPIRED}:
                self._save_grant(row, grant.model_copy(update={"state": GrantState.REVOKED}), now)
