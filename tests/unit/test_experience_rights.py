# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable companion rights against genuine retained authorities
"""Exercise real claimed purchase SQL and active/withdrawn original source lookup."""

import hashlib
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.commerce.protected_file_delivery import ProtectedFileDelivery
from fluctara.commerce.purchase_access import PurchaseAccessService
from fluctara.commerce.purchase_policy import (
    PURCHASE_MEDIA_LICENCE_VERSION,
    PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION,
    PURCHASE_TERMS_VERSION,
)
from fluctara.commerce.store import CommerceStore
from fluctara.contracts.checkout import ProviderEvent, ReceiptSummary
from fluctara.contracts.commerce import (
    ClaimOrder,
    OrderCreate,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.experience_bundle import (
    ExperiencePurchaseReference,
    ExperiencePurchaseSelection,
    ExperienceRights,
    ExperienceWorkspaceReference,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.contracts.purchase_access import PublicPurchaseCreate
from fluctara.db.orm.base import Base
from fluctara.db.orm.commerce import (
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
)
from fluctara.db.orm.programmes import (
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.studio.experience_rights import (
    ExperienceRightsUnavailable,
    experience_reference_options,
    resolve_experience_references,
    verify_experience_rights,
)
from fluctara.workspaces.references import (
    ReferenceConflictError,
    ReferenceNotFoundError,
    ReferenceWithdrawnError,
    discover_reference,
)
from tests.unit.test_purchase_access import (
    ASSET_ID,
    MERCHANT,
    SKU_ID,
    START,
    TOKEN_KEY,
    Clock,
    PurchaseHarness,
)

OWNER = "bundle-buyer"


@pytest.fixture
def purchase() -> Iterator[PurchaseHarness]:
    """Use original ORM/transactions with only commerce/catalogue tables in real SQLite."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            table
            for name, table in Base.metadata.tables.items()
            if name.startswith(("commerce_", "programme_"))
        ],
    )
    db = Session(engine, expire_on_commit=False)
    clock = Clock()
    sku = ProgrammeSku(
        sku_id=SKU_ID,
        programme_id="programme-focus",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=START,
    )
    asset = ProgrammeAsset(
        asset_id=ASSET_ID,
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256="a" * 64,
        media_type="audio/flac",
        byte_length=1024,
        created_at=START,
    )
    db.add_all(
        [
            ProgrammeSkuRecord(
                owner_id=MERCHANT,
                sku_id=SKU_ID,
                programme_id=sku.programme_id,
                version=sku.version,
                sku_json=sku.model_dump_json(),
                created_at=START,
            ),
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=ASSET_ID,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=asset.artifact_sha256,
                created_at=START,
            ),
            ProgrammeVersionStateRecord(
                owner_id=MERCHANT,
                programme_id=sku.programme_id,
                version=sku.version,
                state_revision=1,
                lifecycle="active",
                reason="test",
                changed_at=START,
            ),
        ]
    )
    db.commit()
    store = CommerceStore(db, token_key=TOKEN_KEY, now=clock)
    mail = SQLiteMailStore(":memory:")
    service = PurchaseAccessService(
        db,
        store=store,
        token_key=TOKEN_KEY,
        mail_store=mail,
        mail_service=MailService(mail),
        access_base_url="https://fluctara.test/purchase/access/",
        now=clock,
    )
    try:
        yield PurchaseHarness(db, store, service, mail, clock, asset)
    finally:
        db.close()
        engine.dispose()


def claim_purchase(
    purchase: PurchaseHarness, key: str, *, owner: str = OWNER
) -> ExperiencePurchaseSelection:
    """Prepare, pay, activate and claim through original public commerce transitions."""
    created = purchase.store.create_order(
        MERCHANT, None, OrderCreate(idempotency_key=f"{key}-order", sku_id=SKU_ID)
    )
    request = PublicPurchaseCreate(
        idempotency_key=f"{key}-order",
        sku_id=SKU_ID,
        email="bundle-buyer@example.test",
        terms_version=PURCHASE_TERMS_VERSION,
        media_licence_version=PURCHASE_MEDIA_LICENCE_VERSION,
        statutory_rights_notice_version=PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION,
        immediate_digital_delivery_requested=True,
        statutory_rights_notice_acknowledged=True,
    )
    assets = purchase.service.resolve_assets(MERCHANT, created, {SKU_ID: (ASSET_ID,)})
    purchase_id = purchase.service.prepare(MERCHANT, created, request, assets)
    purchase.store.create_payment_attempt(
        MERCHANT,
        purchase_id,
        created.order.order_id,
        PaymentAttemptCreate(idempotency_key=f"{key}-attempt", attempt_id=f"{key}-attempt"),
    )
    event = ProviderEvent(
        event_id=f"{key}-paid",
        event_type="order.paid",
        occurred_at=purchase.clock(),
        order_id=created.order.order_id,
        attempt_id=f"{key}-attempt",
        provider_checkout_id=f"{key}-checkout",
        provider_order_id=f"{key}-provider-order",
        provider_product_id="bundle-product",
        customer_email=request.email,
        customer_email_verified=True,
        paid=True,
        receipt=ReceiptSummary(
            provider_order_id=f"{key}-provider-order",
            currency="CHF",
            subtotal_amount_minor=4900,
            tax_amount_minor=0,
            total_amount_minor=4900,
            refunded_amount_minor=0,
            receipt_available=True,
        ),
    )
    purchase.service.capture_payer(MERCHANT, event)
    for sequence, target in enumerate((PaymentState.PENDING, PaymentState.CAPTURED), start=1):
        purchase.store.apply_payment_event(
            MERCHANT,
            "provider:polar:sandbox",
            created.order.order_id,
            f"{key}-attempt",
            PaymentEventApply(
                event_id=f"{key}-payment-{sequence}",
                provider_sequence=sequence,
                target=target,
                occurred_at=purchase.clock(),
                reason_code="provider.bundle_test",
            ),
        )
    purchase.service.activate_paid(MERCHANT, event)
    assert created.claim_token is not None
    purchase.store.claim_order(
        MERCHANT,
        owner,
        ClaimOrder(
            idempotency_key=f"{key}-claim",
            order_id=created.order.order_id,
            claim_token=created.claim_token,
        ),
    )
    return ExperiencePurchaseSelection(purchase_id=purchase_id, asset_id=ASSET_ID)


@pytest.fixture
def claimed_selection(purchase: PurchaseHarness) -> ExperiencePurchaseSelection:
    """Create one genuinely account-claimed original purchase for public authority tests."""
    return claim_purchase(purchase, "bundle")


def test_claimed_purchase_is_token_free_exact_and_readonly(
    purchase: PurchaseHarness, claimed_selection: ExperiencePurchaseSelection
) -> None:
    """Retain original licence/digest/window and verify through live account authority."""
    references = resolve_experience_references(
        (claimed_selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    item = references[0]
    assert isinstance(item, ExperiencePurchaseReference)
    assert item.asset.artifact_sha256 == purchase.asset.artifact_sha256
    assert item.media_licence_version == PURCHASE_MEDIA_LICENCE_VERSION
    assert item.expires_at == purchase.clock() + timedelta(days=90)
    wire = item.model_dump_json()
    assert not any(
        text in wire for text in ["@", "session_token", "claim_token", "download_url", "email"]
    )
    assert not purchase.db.new and not purchase.db.dirty and not purchase.db.deleted
    verify_experience_rights(
        ExperienceRights(projection="private", references=references),
        OWNER,
        purchase.db,
        merchant_id=MERCHANT,
        now=purchase.clock(),
    )
    assert (
        resolve_experience_references((), OWNER, purchase.db, merchant_id="", now=purchase.clock())
        == ()
    )
    verify_experience_rights(
        ExperienceRights(projection="teaching"),
        OWNER,
        purchase.db,
        merchant_id="",
        now=purchase.clock(),
    )
    changed = item.model_copy(update={"media_licence_version": "older-original-licence"})
    with pytest.raises(ReferenceConflictError):
        verify_experience_rights(
            ExperienceRights(projection="private", references=(changed,)),
            OWNER,
            purchase.db,
            merchant_id=MERCHANT,
            now=purchase.clock(),
        )


def test_cancelled_membership_preserves_original_paid_file_and_companion_authority(
    purchase: PurchaseHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel a genuine local membership without revoking an independent paid-file purchase.

    Exercise original local demo billing and real encrypted commerce/file services;
    no external payment provider or production purchase is represented by this test.
    """
    original = b"original paid file retained independently of membership"
    asset = purchase.asset.model_copy(
        update={
            "artifact_sha256": hashlib.sha256(original).hexdigest(),
            "byte_length": len(original),
        }
    )
    row = purchase.db.query(ProgrammeAssetRecord).one()
    row.asset_json = asset.model_dump_json()
    row.artifact_sha256 = asset.artifact_sha256
    purchase.db.commit()
    selection = claim_purchase(purchase, "independent-paid-file")
    root = tmp_path / "protected-files"
    path = root / asset.artifact_sha256[:2] / asset.artifact_sha256
    path.parent.mkdir(parents=True)
    path.write_bytes(original)
    files = ProtectedFileDelivery(
        root=root,
        token_key=TOKEN_KEY,
        download_base_url="https://fluctara.test/api/v1/public-purchases/downloads/",
    )
    service = PurchaseAccessService(
        purchase.db,
        store=purchase.store,
        token_key=TOKEN_KEY,
        mail_store=purchase.mail,
        mail_service=MailService(purchase.mail),
        access_base_url="https://fluctara.test/purchase/access/",
        file_delivery=files,
        now=purchase.clock,
    )
    message = purchase.mail.list_outbox(status="queued")[-1]
    token = str(message["text_body"]).split("/purchase/access/", 1)[1].split(".", 1)[0]
    session = service.exchange(MERCHANT, token)
    refs = resolve_experience_references(
        (selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    before = service.authorize_download(MERCHANT, session.session_token, ASSET_ID)
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "membership.db"))
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "false")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    billing = SubscriptionBilling()
    assert billing.provider == "demo"
    checkout = billing.create_checkout_session(OWNER, "pro")
    assert billing.complete_checkout(checkout.session_id, owner=OWNER) is not None
    assert billing.cancel_subscription(OWNER)
    subscription = billing.get_subscription(OWNER)
    assert subscription is not None and subscription["status"] == "canceled"
    assert subscription["canceled_at"]
    for authorization in (
        before,
        service.authorize_download(MERCHANT, session.session_token, ASSET_ID),
    ):
        ticket = urlparse(authorization.download_url).path.rsplit("/", 1)[1]
        item = service.open_file_download(MERCHANT, ticket, None)
        assert b"".join(service.iter_file_bytes(item)) == original
        assert item.artifact_sha256 == asset.artifact_sha256
    assert (
        resolve_experience_references(
            (selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
        )
        == refs
    )
    verify_experience_rights(
        ExperienceRights(projection="private", references=refs),
        OWNER,
        purchase.db,
        merchant_id=MERCHANT,
        now=purchase.clock(),
    )


@pytest.mark.parametrize(
    "case", ["foreign", "missing", "foreign-merchant", "missing-member", "unconfigured"]
)
def test_purchase_reference_cannot_disclose_foreign_or_unpurchased_assets(
    purchase: PurchaseHarness, claimed_selection: ExperiencePurchaseSelection, case: str
) -> None:
    """Owner and immutable member checks precede snapshot disclosure."""
    owner = OWNER
    merchant = MERCHANT
    selection = claimed_selection
    if case == "foreign":
        owner = "other-buyer"
    elif case == "missing":
        selection = selection.model_copy(update={"purchase_id": "missing-purchase"})
    elif case == "foreign-merchant":
        merchant = "other-merchant"
    elif case == "missing-member":
        selection = selection.model_copy(update={"asset_id": "not-purchased"})
    else:
        merchant = ""
    error = ExperienceRightsUnavailable if case == "unconfigured" else ReferenceNotFoundError
    with pytest.raises(error):
        resolve_experience_references(
            (selection,), owner, purchase.db, merchant_id=merchant, now=purchase.clock()
        )


@pytest.mark.parametrize(
    "case", ["revoked-purchase", "revoked-entitlement", "expired-window", "expired-snapshot"]
)
def test_revocation_and_expiry_refuse_current_import(
    purchase: PurchaseHarness, claimed_selection: ExperiencePurchaseSelection, case: str
) -> None:
    """A previously authentic snapshot cannot replace fresh retained permission."""
    refs = resolve_experience_references(
        (claimed_selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    if case == "revoked-purchase":
        row = purchase.db.query(CommercePurchaseAccessRecord).one()
        row.state = "revoked"
    elif case == "revoked-entitlement":
        entitlement = purchase.db.query(CommerceEntitlementRecord).one()
        value = json.loads(entitlement.snapshot_json)
        value["state"] = "revoked"
        entitlement.snapshot_json = json.dumps(value)
    else:
        purchase.clock.advance(days=90)
    purchase.db.commit()
    with pytest.raises(ReferenceWithdrawnError):
        if case == "expired-snapshot":
            verify_experience_rights(
                ExperienceRights(projection="private", references=refs),
                OWNER,
                purchase.db,
                merchant_id=MERCHANT,
                now=purchase.clock(),
            )
        else:
            resolve_experience_references(
                (claimed_selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
            )


@pytest.mark.parametrize(
    "case",
    [
        "owner-snapshot",
        "order-snapshot",
        "activation",
        "consent-hash",
        "consent-shape",
        "licence",
        "missing-asset",
        "asset-id",
        "asset-hash",
        "asset-programme",
        "asset-version",
        "asset-size",
    ],
)
def test_corrupt_retained_purchase_metadata_never_becomes_a_portable_grant(
    purchase: PurchaseHarness, claimed_selection: ExperiencePurchaseSelection, case: str
) -> None:
    """Exercise genuine SQL corruption at each independently owned identity boundary."""
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    if case.endswith("snapshot"):
        entitlement = purchase.db.query(CommerceEntitlementRecord).one()
        value = json.loads(entitlement.snapshot_json)
        value["subject_user_id" if case == "owner-snapshot" else "order_id"] = "different"
        entitlement.snapshot_json = json.dumps(value)
    elif case == "activation":
        row.activated_at = None
    elif case == "consent-hash":
        row.consent_sha256 = "0" * 64
    elif case in {"consent-shape", "licence"}:
        row.consent_json = "[]" if case == "consent-shape" else "{}"
        row.consent_sha256 = hashlib.sha256(row.consent_json.encode()).hexdigest()
    else:
        asset = purchase.db.query(ProgrammeAssetRecord).one()
        if case == "missing-asset":
            purchase.db.delete(asset)
        else:
            value = json.loads(asset.asset_json)
            field = {
                "asset-id": "asset_id",
                "asset-hash": "artifact_sha256",
                "asset-programme": "programme_id",
                "asset-version": "version",
                "asset-size": "byte_length",
            }[case]
            value[field] = (
                0 if case == "asset-size" else "b" * 64 if case == "asset-hash" else "different"
            )
            asset.asset_json = json.dumps(value)
    purchase.db.commit()
    with pytest.raises(ExperienceRightsUnavailable):
        resolve_experience_references(
            (claimed_selection,), OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
        )


def test_workspace_lifecycle_and_pinned_digest_are_rechecked(purchase: PurchaseHarness) -> None:
    """Use actual catalogue versions, including an originally withdrawn source."""
    current = discover_reference(
        "soundscape", "procedural-gentle-rain", "1.0.0", OWNER, purchase.db
    ).reference
    item = ExperienceWorkspaceReference(reference=current)
    refs = resolve_experience_references(
        (item,), OWNER, purchase.db, merchant_id="", now=purchase.clock()
    )
    assert refs == (item,)
    verify_experience_rights(
        ExperienceRights(projection="private", references=refs),
        OWNER,
        purchase.db,
        merchant_id="",
        now=purchase.clock(),
    )
    with pytest.raises(ReferenceConflictError):
        resolve_experience_references(
            (
                ExperienceWorkspaceReference(
                    reference=current.model_copy(update={"sha256": "0" * 64})
                ),
            ),
            OWNER,
            purchase.db,
            merchant_id="",
            now=purchase.clock(),
        )
    withdrawn = discover_reference(
        "soundscape", "procedural-gentle-rain", "0.9.0", OWNER, purchase.db
    ).reference
    with pytest.raises(ReferenceWithdrawnError):
        verify_experience_rights(
            ExperienceRights(
                projection="private",
                references=(ExperienceWorkspaceReference(reference=withdrawn),),
            ),
            OWNER,
            purchase.db,
            merchant_id="",
            now=purchase.clock(),
        )


def test_reference_choices_page_real_claimed_purchases_without_disclosing_foreign_owners(
    purchase: PurchaseHarness,
) -> None:
    """Page33 original paid/claimed purchases without losing a boundary or copying paid bytes."""
    selections = [claim_purchase(purchase, f"page-{index:02}") for index in range(33)]
    first, cursor = experience_reference_options(
        OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    assert len(first) == 39 and cursor is not None
    assert sum(isinstance(item, ExperienceWorkspaceReference) for item in first) == 7
    second, following = experience_reference_options(
        OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock(), cursor=cursor
    )
    assert len(second) == 1 and following is None
    purchases = [
        item for item in (*first, *second) if isinstance(item, ExperiencePurchaseReference)
    ]
    assert {item.purchase_id for item in purchases} == {item.purchase_id for item in selections}
    last = purchases[-1]
    assert experience_reference_options(
        OWNER,
        purchase.db,
        merchant_id=MERCHANT,
        now=purchase.clock(),
        cursor=(last.purchase_id, last.asset.asset_id),
    ) == ((), None)
    foreign, _ = experience_reference_options(
        "other-owner", purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    assert len(foreign) == 7 and all(
        isinstance(item, ExperienceWorkspaceReference) for item in foreign
    )
    unconfigured, _ = experience_reference_options(
        OWNER, purchase.db, merchant_id="", now=purchase.clock()
    )
    assert len(unconfigured) == 7
    assert not purchase.db.new and not purchase.db.dirty


def test_reference_choices_do_not_offer_a_revoked_original_purchase(
    purchase: PurchaseHarness, claimed_selection: ExperiencePurchaseSelection
) -> None:
    """Retained revoked rows advance safely without publishing a stale companion choice."""
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.state = "revoked"
    purchase.db.commit()
    choices, cursor = experience_reference_options(
        OWNER, purchase.db, merchant_id=MERCHANT, now=purchase.clock()
    )
    assert len(choices) == 7 and cursor is None
