# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal from a contract
"""A withdrawal is stored sealed, confirmed at once and never lost without a word."""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from shutil import copy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.api.v1.purchase_page_shell import RECOVERY_PATH, WITHDRAWAL_PATH
from fluctara.commerce.purchase_custody import PurchaseCustody, PurchaseCustodyError
from fluctara.commerce.withdrawal import (
    MAX_CONFIRMATIONS_PER_WINDOW,
    WithdrawalService,
)
from fluctara.contracts.withdrawal import WithdrawalStatement
from fluctara.db import engine as engine_module
from fluctara.db.engine import init_db, sqlite_url_for_path
from fluctara.db.models import (
    Base,
    CommerceDeliveryRecord,
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
    CommerceWithdrawalRecord,
)
from fluctara.mail.provider import get_mail_store, reset_mail_provider
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from tests.page_tree import Element, read_page

KEY = b"synthetic-commerce-custody-key-of-32-bytes"
MERCHANT = "merchant-test"
NOW = datetime(2026, 12, 26, 10, 30, 15, tzinfo=UTC)
FORM = {"name": "Jana Příkladová", "contract": "Instant Calm", "email": "buyer@example.com"}


@dataclass
class Desk:
    """One withdrawal service over a real database and a real mail queue."""

    db: Session
    mail: SQLiteMailStore
    custody: PurchaseCustody = field(default_factory=lambda: PurchaseCustody(KEY))
    now: datetime = NOW

    @property
    def service(self) -> WithdrawalService:
        """Build the service that reads the clock of this desk."""
        return WithdrawalService(
            self.db,
            custody=self.custody,
            mail_store=self.mail,
            mail_service=MailService(self.mail),
            now=lambda: self.now,
        )

    def messages(self, key: str) -> list[str]:
        """Return the texts queued under one kind of idempotency key."""
        return [
            str(row["text_body"])
            for row in self.mail.list_outbox()
            if str(row["idempotency_key"]).startswith(key)
        ]


@pytest.fixture(scope="module")
def empty_shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Create the schema once; every test works on a copy of its own."""
    path = tmp_path_factory.mktemp("schema") / "shop.db"
    engine = create_engine(sqlite_url_for_path(path))
    Base.metadata.create_all(engine)
    engine.dispose()
    return path


@pytest.fixture
def desk(empty_shop: Path, tmp_path: Path) -> Iterator[Desk]:
    """Open a copy of the empty shop with a mail queue of its own."""
    engine = create_engine(sqlite_url_for_path(copy(empty_shop, tmp_path)))
    mail = SQLiteMailStore(str(tmp_path / "mail.db"))
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        yield Desk(db, mail)
    mail.close()
    engine.dispose()


def _purchase(desk: Desk, order: str, *, paid: bool, fetched: datetime | None) -> None:
    """Store a purchase of the test address with two files."""
    digest = desk.custody.email_digest(FORM["email"])
    desk.db.add(
        CommercePurchaseAccessRecord(
            merchant_id=MERCHANT,
            purchase_id=f"purchase-{order}",
            order_id=order,
            email_digest=digest,
            email_ciphertext=desk.custody.seal(FORM["email"]),
            claim_token_ciphertext=desk.custody.seal("claim"),
            consent_json="{}",
            consent_sha256="0" * 64,
            state="active" if paid else "awaiting_payment",
            activated_at=NOW - timedelta(days=2) if paid else None,
        )
    )
    for asset_id, first in (("audio-flac", fetched), ("audio-mp3", None)):
        desk.db.add(
            CommercePurchaseAssetRecord(
                merchant_id=MERCHANT,
                purchase_id=f"purchase-{order}",
                asset_id=asset_id,
                asset_sha256="1" * 64,
                first_download_at=first,
            )
        )
    desk.db.commit()


def test_a_statement_is_sealed_and_confirmed_with_its_content_and_time(desk: Desk) -> None:
    """The confirmation repeats the statement; the database keeps none of it readable."""
    receipt = desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    assert receipt.received_at == NOW
    assert receipt.statement_id.startswith("W-")

    row = desk.db.query(CommerceWithdrawalRecord).one()
    stored = " ".join(str(value) for value in vars(row).values())
    for text in FORM.values():
        assert text not in stored
        assert text in desk.custody.unseal(row.statement_ciphertext)

    [confirmation] = desk.messages("withdrawal-receipt:")
    for text in (*FORM.values(), receipt.statement_id, "26 December 2026, 10:30:15 UTC"):
        assert text in confirmation
    assert [row["to_email"] for row in desk.mail.list_outbox()] == [
        FORM["email"],
        "support@fluctara.com",
    ]


@pytest.mark.parametrize("size", [0, 5, 12, 13, 40])
def test_a_damaged_sealed_value_is_refused(size: int) -> None:
    """A value that was cut, also to less than a nonce, opens nothing."""
    custody = PurchaseCustody(KEY)
    sealed = custody.seal("Jana Příkladová, Instant Calm")
    prefix, _, body = sealed.rpartition(":")
    raw = base64.urlsafe_b64decode(body)
    assert len(raw) > size
    cut = f"{prefix}:{base64.urlsafe_b64encode(raw[:size]).decode()}"
    with pytest.raises(PurchaseCustodyError, match="failed authentication"):
        custody.unseal(cut)
    with pytest.raises(PurchaseCustodyError, match="format is unsupported"):
        custody.unseal(body)


def test_the_support_address_learns_what_decides_about_the_right(desk: Desk) -> None:
    """Payment and first download come from the server's records, not from the consumer."""
    _purchase(desk, "order-new", paid=True, fetched=None)
    _purchase(desk, "order-used", paid=True, fetched=NOW - timedelta(days=1))
    _purchase(desk, "order-open", paid=False, fetched=None)
    desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    [notice] = desk.messages("withdrawal-notice:")
    assert (
        "Order order-new: active, paid 24 December 2026, 10:30:15 UTC, no download recorded."
        in notice
    )
    assert "first download 25 December 2026, 10:30:15 UTC." in notice
    assert "Order order-open: awaiting_payment, not paid, no download recorded." in notice
    [confirmation] = desk.messages("withdrawal-receipt:")
    assert "order-new" not in confirmation, "a form must not tell who bought something"


def test_an_unknown_address_gets_the_same_confirmation(desk: Desk) -> None:
    """A membership or another address of payment is no reason to refuse a statement."""
    desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    [notice] = desk.messages("withdrawal-notice:")
    assert "No purchase of a programme without an account is stored under this address." in notice
    assert len(desk.messages("withdrawal-receipt:")) == 1


def test_a_second_click_keeps_the_first_number_and_time(desk: Desk) -> None:
    """The same statement within a day is one statement; a day later it is a new one."""
    first = desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    desk.now = NOW + timedelta(hours=23)
    assert desk.service.declare(MERCHANT, WithdrawalStatement(**FORM)) == first
    assert len(desk.mail.list_outbox()) == 2
    desk.now = NOW + timedelta(hours=25)
    later = desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    assert later.statement_id != first.statement_id
    assert later.received_at == desk.now


@pytest.mark.parametrize("opened", [False, True])
def test_a_download_through_an_account_counts_as_a_download(desk: Desk, opened: bool) -> None:
    """After a claim the files go out with a delivery ticket, which support has to know."""
    _purchase(desk, "order-claimed", paid=True, fetched=None)
    desk.db.add(
        CommerceEntitlementRecord(
            merchant_id=MERCHANT,
            entitlement_id="entitlement-claimed",
            order_id="order-claimed",
            subject_user_id="buyer",
            snapshot_json="{}",
            revision=1,
        )
    )
    desk.db.add(
        CommerceDeliveryRecord(
            merchant_id=MERCHANT,
            delivery_id="delivery-claimed",
            entitlement_id="entitlement-claimed",
            subject_user_id="buyer",
            asset_id="audio-flac",
            token_sha256="2" * 64,
            asset_sha256="1" * 64,
            state="active",
            request_count=int(opened),
            snapshot_json="{}",
            revision=1,
            expires_at=NOW + timedelta(hours=1),
            created_at=NOW - timedelta(hours=1),
        )
    )
    desk.db.commit()
    desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))
    [notice] = desk.messages("withdrawal-notice:")
    assert ("first download 26 December 2026, 09:30:15 UTC." in notice) is opened
    assert ("no download recorded." in notice) is not opened


def _fill_with_strangers(desk: Desk, email: str) -> None:
    """Send as many invented statements for one address as get a confirmation."""
    for number in range(MAX_CONFIRMATIONS_PER_WINDOW):
        invented = {"name": "Nobody", "contract": f"Programme {number}", "email": email}
        desk.service.declare(MERCHANT, WithdrawalStatement(**invented))


def test_strangers_cannot_block_the_statement_of_a_consumer(desk: Desk) -> None:
    """Every statement is stored and reported; only the mails to the address are limited."""
    _purchase(desk, "order-new", paid=True, fetched=None)
    _fill_with_strangers(desk, FORM["email"])
    assert len(desk.messages("withdrawal-receipt:")) == MAX_CONFIRMATIONS_PER_WINDOW

    receipt = desk.service.declare(MERCHANT, WithdrawalStatement(**FORM))

    assert not receipt.confirmed_by_mail
    assert receipt.received_at == NOW
    rows = desk.db.query(CommerceWithdrawalRecord).all()
    assert [row.statement_id for row in rows].count(receipt.statement_id) == 1
    assert len(desk.messages("withdrawal-receipt:")) == MAX_CONFIRMATIONS_PER_WINDOW
    [notice] = [text for text in desk.messages("withdrawal-notice:") if FORM["name"] in text]
    assert "Confirm this statement to the consumer yourself." in notice
    assert "Order order-new: active" in notice
    other = WithdrawalStatement(**{**FORM, "email": "other@example.com"})
    assert desk.service.declare(MERCHANT, other).confirmed_by_mail


def test_another_letter_case_is_the_same_address(desk: Desk) -> None:
    """It finds the purchase and opens no second allowance of mails to one mailbox."""
    _purchase(desk, "order-new", paid=True, fetched=None)
    written = {**FORM, "email": "Buyer@Example.com"}
    _fill_with_strangers(desk, FORM["email"])
    receipt = desk.service.declare(MERCHANT, WithdrawalStatement(**written))
    assert not receipt.confirmed_by_mail
    [notice] = [text for text in desk.messages("withdrawal-notice:") if "Buyer@" in text]
    assert "Order order-new: active" in notice


def test_a_template_field_inside_a_statement_stays_text(desk: Desk) -> None:
    """Braces and line breaks of a consumer neither fill a field nor add a line."""
    written = {**FORM, "name": "{support_email}\nReceived: never", "contract": "{0}  {x}"}
    desk.service.declare(MERCHANT, WithdrawalStatement(**written))
    [confirmation] = desk.messages("withdrawal-receipt:")
    assert "Name: {support_email} Received: never\n" in confirmation
    assert "Contract: {0} {x}\n" in confirmation


@pytest.fixture
def site(app: FastAPI, empty_shop: Path, tmp_path: Path) -> Iterator[TestClient]:
    """Serve the application with a shop key, a database and a mail queue of its own."""
    settings = {
        "FLUCTARA_COMMERCE_OWNER_ID": MERCHANT,
        "FLUCTARA_COMMERCE_TOKEN_SECRET": KEY.decode(),
        "FLUCTARA_MAIL_DB_PATH": str(tmp_path / "mail.db"),
    }
    before = {name: os.environ.get(name) for name in settings}
    engine, factory = engine_module._engine, engine_module._SessionLocal
    os.environ.update(settings)
    reset_mail_provider()
    init_db(sqlite_url_for_path(copy(empty_shop, tmp_path)))
    client = TestClient(app, base_url="https://testserver")
    try:
        yield client
    finally:
        client.close()
        reset_mail_provider(close_store=True)
        engine_module.get_engine().dispose()
        engine_module._engine, engine_module._SessionLocal = engine, factory
        for name, value in before.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


def _field(page: str, name: str) -> Element:
    """Return one input of the form."""
    [form] = read_page(page).every("form")
    [found] = form.every("input", name=name)
    return found


def test_a_consumer_withdraws_without_an_account(site: TestClient) -> None:
    """Every purchase page leads to the form; one button sends it, and the answer is proof."""
    assert f'<a href="{WITHDRAWAL_PATH}">Withdraw from contract here</a>' in (
        site.get(RECOVERY_PATH).text
    )
    page = site.get(WITHDRAWAL_PATH)
    assert page.status_code == 200
    [form] = read_page(page.text).every("form")
    assert [button.text for button in form.every("button")] == ["Confirm withdrawal"]
    labels = {label["for"] for label in form.every("label")}
    assert labels == {field["id"] for field in form.every("input")}

    answer = site.post(WITHDRAWAL_PATH, data=FORM)
    assert answer.status_code == 200
    assert "We received your withdrawal" in answer.text
    assert " UTC</p>" in answer.text
    assert FORM["email"] not in answer.text
    for response in (page, answer):
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
    assert {row["to_email"] for row in get_mail_store().list_outbox()} == {
        FORM["email"],
        "support@fluctara.com",
    }


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"name": "  "}, "Enter your name, at most 200 characters."),
        ({"contract": "x" * 301}, "Say which purchase or membership it is"),
        ({"email": "nobody"}, "Enter a valid email address."),
    ],
)
def test_a_form_with_a_fault_comes_back_filled_in(
    site: TestClient, changed: dict[str, str], reason: str
) -> None:
    """The page says what to change and keeps the rest, escaped."""
    typed = {**FORM, "contract": '"><script>', **changed}
    answer = site.post(WITHDRAWAL_PATH, data=typed)
    assert answer.status_code == 400
    [alert] = read_page(answer.text).every(role="alert")
    assert reason in alert.text
    assert "<script>" not in answer.text
    for name, value in typed.items():
        assert _field(answer.text, name)["value"] == value
    assert get_mail_store().list_outbox() == []


@pytest.mark.parametrize(
    ("body", "headers", "status"),
    [
        ("name=a", {}, 400),
        ("name=a&contract=b&email=a%40example.com&email=b%40example.com", {}, 400),
        ("name=a&contract=b&email=a%40example.com&more=1&again=2", {}, 400),
        ("%FF", {}, 400),
        ("name=" + "x" * 20_000, {}, 413),
        ("name=a", {"Content-Type": "application/json"}, 415),
        ("name=a", {"Origin": "https://unrelated.example"}, 403),
        ("name=a", {"Origin": "null", "Sec-Fetch-Site": "cross-site"}, 403),
    ],
)
def test_a_request_that_is_not_the_form_is_refused(
    site: TestClient, body: str, headers: dict[str, str], status: int
) -> None:
    """Nothing is stored for another encoding, origin, size or set of fields."""
    sent = {"Content-Type": "application/x-www-form-urlencoded", **headers}
    answer = site.post(WITHDRAWAL_PATH, content=body, headers=sent)
    assert answer.status_code == status
    assert 'role="alert"' in answer.text
    assert get_mail_store().list_outbox() == []


def test_buyers_and_a_crowd_leave_a_way_to_withdraw(site: TestClient) -> None:
    """Refused purchases do not close the form, and its own refusal names the way by mail."""
    office = TestClient(site.app, client=("198.51.100.7", 50_000))
    purchase = "/api/v1/public-purchases/recovery"
    assert {office.post(purchase, json={}).status_code for _ in range(9)} == {422}
    assert office.post(RECOVERY_PATH, data={}).status_code != 429
    assert office.post(RECOVERY_PATH, data={}).status_code == 429
    assert office.post(purchase, json={}).status_code == 429

    unfinished = {**FORM, "email": ""}
    assert {office.post(WITHDRAWAL_PATH, data=unfinished).status_code for _ in range(60)} == {400}
    refused = office.post(WITHDRAWAL_PATH, data=FORM)
    assert (refused.status_code, refused.headers["x-ratelimit-scope"]) == (429, "client")
    assert 1 <= int(refused.headers["retry-after"]) <= 301
    page = office.get("/health").headers
    for name in ("content-security-policy", "strict-transport-security", "x-frame-options"):
        assert refused.headers[name] == page[name]
    assert refused.headers["referrer-policy"] == "no-referrer"
    [alert] = read_page(refused.text).every(role="alert")
    [mail] = alert.every("a")
    assert mail["href"] == f"mailto:{mail.text}"
    assert "counts just the same" in alert.text

    home = TestClient(site.app, client=("203.0.113.9", 50_000))
    assert home.post(WITHDRAWAL_PATH, data=FORM).status_code == 200


def test_a_closed_shop_still_names_the_way_by_mail(site: TestClient) -> None:
    """Without a shop key the form opens, and sending it says what counts just the same."""
    del os.environ["FLUCTARA_COMMERCE_TOKEN_SECRET"]
    assert site.get(WITHDRAWAL_PATH).status_code == 200
    answer = site.post(WITHDRAWAL_PATH, data=FORM)
    assert answer.status_code == 503
    assert answer.headers["content-type"].startswith("text/html")
    assert "mailto:support@fluctara.com" in answer.text
    assert "counts just the same" in answer.text


def test_a_mail_queue_that_fails_does_not_claim_a_confirmation(site: TestClient) -> None:
    """The statement is kept; sending it again queues the messages under the same number."""
    get_mail_store().close()
    answer = site.post(WITHDRAWAL_PATH, data=FORM)
    assert answer.status_code == 503
    assert "Your statement was not confirmed here." in answer.text
    reset_mail_provider()
    again = site.post(WITHDRAWAL_PATH, data=FORM)
    assert again.status_code == 200
    with engine_module.get_session() as db:
        number = db.query(CommerceWithdrawalRecord).one().statement_id
    assert number in again.text
    assert len(get_mail_store().list_outbox()) == 2


def test_a_statement_after_many_others_is_received_and_confirmed_by_hand(
    site: TestClient,
) -> None:
    """The page gives the number at once and says why no mail follows."""
    for number in range(MAX_CONFIRMATIONS_PER_WINDOW):
        data = {**FORM, "contract": f"Programme {number}"}
        answer = site.post(WITHDRAWAL_PATH, data=data)
        assert "We send a confirmation with the content of your statement" in answer.text
    answer = site.post(WITHDRAWAL_PATH, data=FORM)
    assert answer.status_code == 200
    assert "We received your withdrawal" in answer.text
    assert "we confirm this statement by hand" in " ".join(answer.text.split())
