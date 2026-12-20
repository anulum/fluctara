# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passkey store tests
"""Real SQLite tests for one-use ceremonies and credential state."""

from __future__ import annotations

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import NotRequired, TypedDict, Unpack

import pytest

from fluctara.platform import passkey_store
from fluctara.platform.passkey_store import PASSKEY_CHALLENGE_TTL_S, PasskeyStore
from tests.sqlite_connection_observer import assert_connections_closed, observe_connections


class _CredentialFields(TypedDict, total=False):
    """Fields a test replaces on the default credential, typed as the store takes them."""

    user_id: str
    public_key: bytes
    sign_count: int
    device_type: str
    backed_up: bool
    transports: list[str]
    label: str
    attestation_fmt: str
    now: int | None


class _Credential(TypedDict):
    """Every field the store receives for one credential."""

    credential_id: bytes
    user_id: str
    public_key: bytes
    sign_count: int
    device_type: str
    backed_up: bool
    transports: list[str]
    label: str
    attestation_fmt: NotRequired[str]
    now: NotRequired[int | None]


def _add(
    store: PasskeyStore,
    credential_id: bytes = b"credential-1",
    **overrides: Unpack[_CredentialFields],
) -> None:
    """Insert a baseline passkey credential with optional field overrides."""
    values: _Credential = {
        "credential_id": credential_id,
        "user_id": "user-1",
        "public_key": b"cose-public-key",
        "sign_count": 0,
        "device_type": "single_device",
        "backed_up": False,
        "transports": ["internal", "usb"],
        "label": "Laptop",
        "now": 100,
        **overrides,
    }
    store.add_credential(**values)


def test_authentication_challenges_stay_inside_the_cap() -> None:
    """Options ceremonies cannot grow without bound, and registration rows stay."""
    store = PasskeyStore()
    store.begin_challenge("registration", "user-1", now=100)
    assert passkey_store.PASSKEY_AUTHENTICATION_CHALLENGE_CAP == 1024
    issued = [store.begin_challenge("authentication", None, now=100)[0] for _ in range(1024)]
    assert store.count_challenges("authentication") == 1024
    for _ in range(2):
        store.begin_challenge("authentication", None, now=100)
    assert store.count_challenges("authentication") == 1024
    assert store.count_challenges("registration") == 1
    assert store.count_challenges() == 1025
    newest, _ = store.begin_challenge("authentication", None, now=100)
    assert store.count_challenges("authentication") == 1024
    assert store.consume_challenge(newest, "authentication", now=100) is not None
    for token in issued[:3]:
        assert store.consume_challenge(token, "authentication", now=100) is None
    assert store.consume_challenge(issued[3], "authentication", now=100) is not None


def test_negative_challenge_cap_stops_on_empty_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """A misconfigured negative cap exhausts the table without looping."""
    monkeypatch.setattr(passkey_store, "PASSKEY_AUTHENTICATION_CHALLENGE_CAP", -1)
    empty_cap_store = PasskeyStore()
    empty_cap_store.begin_challenge("authentication", None, now=200)
    assert empty_cap_store.count_challenges("authentication") == 0


def test_one_client_cannot_fill_the_authentication_table() -> None:
    """A network that asks for options repeatedly keeps only its own quota."""
    store = PasskeyStore()
    store.begin_challenge("registration", "user-1", now=100)
    assert passkey_store.PASSKEY_AUTHENTICATION_CLIENT_QUOTA == 8
    issued = [
        store.begin_challenge("authentication", None, now=100, client_key="203.0.113.20")[0]
        for _ in range(11)
    ]
    other, _ = store.begin_challenge("authentication", None, now=100, client_key="203.0.113.10")
    assert store.count_challenges("authentication") == 9
    assert store.count_challenges("registration") == 1
    assert store.consume_challenge(other, "authentication", now=120) is not None
    for token in issued[:3]:
        assert store.consume_challenge(token, "authentication", now=120) is None
    for token in issued[3:]:
        assert store.consume_challenge(token, "authentication", now=120) is not None


def test_a_full_table_evicts_the_client_holding_the_most() -> None:
    """The busiest client's oldest ceremony goes, and a quieter client's stays."""
    store = PasskeyStore()
    legit, _ = store.begin_challenge("authentication", None, now=100, client_key="203.0.113.10")
    # Every other client holds one row, leaving three slots for the busiest client.
    for index in range(1020):
        store.begin_challenge("authentication", None, now=100, client_key=f"client-{index}")
    hog = [
        store.begin_challenge("authentication", None, now=100, client_key="203.0.113.20")[0]
        for _ in range(4)
    ]
    assert store.count_challenges("authentication") == 1024
    assert store.consume_challenge(legit, "authentication", now=120) is not None
    assert store.consume_challenge(hog[-1], "authentication", now=120) is not None
    assert store.consume_challenge(hog[0], "authentication", now=120) is None


def test_a_ceremony_survives_1024_challenges_from_another_source() -> None:
    """One source's flood does not erase a ceremony that client still holds."""
    store = PasskeyStore()
    issued_at = 1_700_000_000
    legit, _ = store.begin_challenge(
        "authentication", None, now=issued_at, client_key="203.0.113.10"
    )
    for _ in range(1024):
        store.begin_challenge("authentication", None, now=issued_at, client_key="203.0.113.20")
    assert store.count_challenges("authentication") == 9
    assert store.consume_challenge(legit, "authentication", now=issued_at + 20) is not None


def test_challenge_is_random_purpose_bound_and_one_use() -> None:
    """Issued challenges carry 32 random bytes, bind epoch, and succeed only once."""
    store = PasskeyStore()
    token, challenge = store.begin_challenge("registration", "user-1", now=100)
    second_token, second_challenge = store.begin_challenge("registration", "user-1", now=100)

    assert token != second_token
    assert challenge != second_challenge
    assert len(challenge) == 32
    consumed = store.consume_challenge(token, "registration", now=101)
    assert consumed is not None
    assert consumed.user_id == "user-1"
    assert consumed.challenge == challenge
    assert consumed.security_epoch == 0
    assert store.consume_challenge(token, "registration", now=101) is None


def test_wrong_purpose_consumes_challenge_and_expiry_is_fail_closed() -> None:
    """Mismatched ceremony purposes burn the token, and expired challenges return None."""
    store = PasskeyStore()
    wrong_token, _ = store.begin_challenge("registration", "user-1", now=100)
    assert store.consume_challenge(wrong_token, "authentication", now=101) is None
    assert store.consume_challenge(wrong_token, "registration", now=101) is None

    expired_token, _ = store.begin_challenge("authentication", None, now=100)
    assert (
        store.consume_challenge(
            expired_token,
            "authentication",
            now=100 + PASSKEY_CHALLENGE_TTL_S + 1,
        )
        is None
    )


def test_concurrent_challenge_consumers_have_exactly_one_winner() -> None:
    """Concurrent attempts to consume one challenge yield exactly one winner."""
    store = PasskeyStore()
    token, _ = store.begin_challenge("authentication", "user-1", now=100)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda _index: store.consume_challenge(token, "authentication", now=101),
                range(8),
            )
        )
    assert sum(result is not None for result in results) == 1


@pytest.mark.parametrize(
    ("purpose", "user_id"),
    [
        ("unknown", "user-1"),
        ("registration", None),
        ("registration", ""),
        ("registration", "x" * 129),
    ],
)
def test_invalid_challenge_inputs_are_rejected(purpose: str, user_id: str | None) -> None:
    """Invalid purpose, user identifier, or client_key inputs raise ValueError."""
    store = PasskeyStore()
    with pytest.raises(ValueError):
        store.begin_challenge(purpose, user_id)
    with pytest.raises(ValueError, match="invalid passkey challenge client"):
        store.begin_challenge("authentication", None, client_key="")
    with pytest.raises(ValueError, match="invalid passkey challenge client"):
        store.begin_challenge("authentication", None, client_key="x" * 65)


def test_security_epoch_rotation_invalidates_only_owned_registration_challenges() -> None:
    """Rotating one account's epoch invalidates only its own epoch-bound ceremonies."""
    store = PasskeyStore()
    owned, _ = store.begin_challenge("registration", "user-1", now=100)
    foreign, _ = store.begin_challenge("registration", "user-2", now=100)
    authentication, _ = store.begin_challenge("authentication", "user-1", now=100)

    assert store.security_epoch("user-1") == 0
    assert store.rotate_security_epoch("user-1") == 1
    assert store.security_epoch("user-1") == 1
    assert store.consume_challenge(owned, "registration", now=101) is None
    assert store.consume_challenge(foreign, "registration", now=101) is not None
    auth_result = store.consume_challenge(authentication, "authentication", now=101)
    assert auth_result is not None
    assert auth_result.security_epoch is None

    replacement, _ = store.begin_challenge(
        "registration",
        "user-1",
        now=102,
        expected_security_epoch=1,
    )
    replacement_result = store.consume_challenge(replacement, "registration", now=103)
    assert replacement_result is not None
    assert replacement_result.security_epoch == 1


def test_registration_start_rejects_an_intervening_epoch_rotation() -> None:
    """Stale or negative expected_security_epoch values fail before persisting a ceremony."""
    store = PasskeyStore()
    observed = store.security_epoch("user-1")
    store.rotate_security_epoch("user-1")

    with pytest.raises(ValueError, match="epoch changed"):
        store.begin_challenge(
            "registration",
            "user-1",
            expected_security_epoch=observed,
        )
    with pytest.raises(ValueError, match="invalid expected"):
        store.begin_challenge(
            "registration",
            "user-1",
            expected_security_epoch=-1,
        )


@pytest.mark.parametrize("user_id", ["", "x" * 129])
def test_invalid_security_epoch_user_is_rejected(user_id: str) -> None:
    """Empty or oversized user identifiers are refused by security_epoch helpers."""
    store = PasskeyStore()
    with pytest.raises(ValueError, match="security-epoch user"):
        store.security_epoch(user_id)
    with pytest.raises(ValueError, match="security-epoch user"):
        store.rotate_security_epoch(user_id)


def test_epoch_rotation_rolls_back_without_losing_challenge() -> None:
    """An aborted SQLite write during epoch rotation rolls back without breaking challenges."""
    store = PasskeyStore()
    token, _ = store.begin_challenge("registration", "user-1", now=100)
    store._conn().execute(
        "CREATE TRIGGER abort_epoch_insert BEFORE INSERT ON passkey_security_epochs "
        "BEGIN SELECT RAISE(ABORT, 'epoch-stop'); END"
    )
    store._conn().commit()

    with pytest.raises(sqlite3.IntegrityError, match="epoch-stop"):
        store.rotate_security_epoch("user-1")

    store._conn().execute("DROP TRIGGER abort_epoch_insert")
    store._conn().commit()
    assert store.security_epoch("user-1") == 0
    assert store.consume_challenge(token, "registration", now=101) is not None


@pytest.mark.parametrize("stored", ["corrupt", -1])
def test_corrupt_security_epoch_fails_closed(stored: object) -> None:
    """Non-integer or negative stored security_epoch values raise RuntimeError."""
    store = PasskeyStore()
    store._conn().execute(
        "INSERT INTO passkey_security_epochs (user_id, security_epoch) VALUES ('user-1', ?)",
        (stored,),
    )
    store._conn().commit()

    with pytest.raises(RuntimeError, match="stored passkey security epoch"):
        store.security_epoch("user-1")


def test_security_epoch_refuses_sqlite_integer_overflow() -> None:
    """Epoch rotation refuses to overflow the signed 64-bit SQLite integer maximum."""
    store = PasskeyStore()
    store._conn().execute(
        "INSERT INTO passkey_security_epochs (user_id, security_epoch) VALUES ('user-1', ?)",
        ((1 << 63) - 1,),
    )
    store._conn().commit()

    with pytest.raises(OverflowError, match="epoch exhausted"):
        store.rotate_security_epoch("user-1")


def test_legacy_unbound_registration_challenge_fails_closed(tmp_path: Path) -> None:
    """Pre-migration registration challenges lacking a bound epoch fail closed on consume."""
    db_path = tmp_path / "legacy-auth.db"
    token = "legacy-registration-token"
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "CREATE TABLE passkey_challenges ("
            "token_hash BLOB PRIMARY KEY, purpose TEXT NOT NULL, user_id TEXT, "
            "challenge BLOB NOT NULL, expires_at INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO passkey_challenges VALUES (?, 'registration', 'user-1', ?, 500)",
            (hashlib.sha256(token.encode("utf-8")).digest(), b"legacy-challenge"),
        )

    store = PasskeyStore(db_path)
    assert store.consume_challenge(token, "registration", now=100) is None


def test_invalid_consume_inputs_do_not_raise() -> None:
    """Malformed consume_challenge arguments return None instead of raising."""
    store = PasskeyStore()
    assert store.consume_challenge("", "registration") is None
    assert store.consume_challenge("x" * 257, "registration") is None
    assert store.consume_challenge("present", "unknown") is None


def test_credentials_persist_without_private_key_material(tmp_path: Path) -> None:
    """Persisted credentials round-trip across store restarts with only public key bytes."""
    db_path = tmp_path / "auth.db"
    first = PasskeyStore(db_path)
    _add(first)
    first.close()

    restarted = PasskeyStore(db_path)
    item = restarted.get_credential(b"credential-1")
    assert item is not None
    assert item.user_id == "user-1"
    assert item.public_key == b"cose-public-key"
    assert item.transports == ("internal", "usb")
    assert item.label == "Laptop"
    assert item.last_used_at is None
    assert restarted.has_credentials("user-1") is True
    assert restarted.has_credentials("other") is False

    with closing(sqlite3.connect(db_path)) as conn, conn:
        row = conn.execute("SELECT credential_id, public_key FROM passkey_credentials").fetchone()
    assert row == (b"credential-1", b"cose-public-key")


def test_list_is_owner_scoped_and_delete_checks_owner() -> None:
    """Listing orders by creation time per owner and deletion enforces credential ownership."""
    store = PasskeyStore()
    _add(store, b"second", now=200, label="Phone")
    _add(store, b"first", now=100)
    _add(store, b"foreign", user_id="user-2")

    assert [item.credential_id for item in store.list_credentials("user-1")] == [
        b"first",
        b"second",
    ]
    assert store.delete_credential("user-2", b"first") is False
    assert store.delete_credential("user-1", b"first") is True
    assert store.get_credential(b"first") is None


def test_duplicate_credential_id_is_rejected() -> None:
    """Inserting a duplicate credential_id fails with sqlite3.IntegrityError."""
    store = PasskeyStore()
    _add(store)
    with pytest.raises(sqlite3.IntegrityError):
        _add(store)


class _CredentialCase(_CredentialFields, total=False):
    """One credential override, the identifier included, as a test case gives it."""

    credential_id: bytes


# Every value has the type the store takes; each is refused for its value alone.
_INVALID_CREDENTIALS: list[_CredentialCase] = [
    {"credential_id": b""},
    {"credential_id": b"x" * 1025},
    {"public_key": b""},
    {"public_key": b"x" * 4097},
    {"user_id": ""},
    {"user_id": "x" * 129},
    {"sign_count": -1},
    {"device_type": ""},
    {"device_type": "x" * 65},
    {"transports": ["telepathy"]},
    {"label": ""},
    {"label": "x" * 65},
    {"attestation_fmt": "   "},
    {"attestation_fmt": "x" * 65},
]


@pytest.mark.parametrize("overrides", _INVALID_CREDENTIALS)
def test_invalid_credential_state_is_rejected(overrides: _CredentialCase) -> None:
    """Invalid credential fields fail validation before reaching SQLite."""
    with pytest.raises(ValueError):
        _add(PasskeyStore(), **overrides)


def test_transports_are_deduplicated_and_sorted() -> None:
    """Stored authenticator transports are deduplicated and deterministically sorted."""
    store = PasskeyStore()
    _add(store, transports=["usb", "internal", "usb"])
    item = store.get_credential(b"credential-1")
    assert item is not None
    assert item.transports == ("internal", "usb")


def test_authentication_counter_update_is_compare_and_swap() -> None:
    """Sign-count advancement succeeds only when the stored counter matches expected_sign_count."""
    store = PasskeyStore()
    _add(store, sign_count=4)
    assert store.mark_authenticated(
        b"credential-1",
        expected_sign_count=4,
        new_sign_count=5,
        backed_up=True,
        now=300,
    )
    assert not store.mark_authenticated(
        b"credential-1",
        expected_sign_count=4,
        new_sign_count=6,
        backed_up=False,
    )
    assert not store.mark_authenticated(
        b"credential-1",
        expected_sign_count=-1,
        new_sign_count=6,
        backed_up=False,
    )
    item = store.get_credential(b"credential-1")
    assert item is not None
    assert item.sign_count == 5
    assert item.backed_up is True
    assert item.last_used_at == 300


def test_challenge_consume_rolls_back_when_sqlite_aborts() -> None:
    """An aborted SQLite delete during consume_challenge rolls back cleanly."""
    store = PasskeyStore()
    token, _ = store.begin_challenge("registration", "user-1", now=100)
    store._conn().execute(
        "CREATE TRIGGER abort_challenge_delete BEFORE DELETE ON passkey_challenges "
        "BEGIN SELECT RAISE(ABORT, 'stop'); END"
    )
    store._conn().commit()
    with pytest.raises(sqlite3.IntegrityError, match="stop"):
        store.consume_challenge(token, "registration", now=101)
    store._conn().execute("DROP TRIGGER abort_challenge_delete")
    store._conn().commit()
    assert store.consume_challenge(token, "registration", now=101) is not None


def test_corrupted_transport_shape_is_detected() -> None:
    """Corrupted transports raise RuntimeError and corrupted challenge metadata fails closed."""
    store = PasskeyStore()
    _add(store)
    store._conn().execute(
        "UPDATE passkey_credentials SET transports_json = ? WHERE credential_id = ?",
        ('{"not":"a-list"}', b"credential-1"),
    )
    store._conn().commit()
    with pytest.raises(RuntimeError, match="transports"):
        store.get_credential(b"credential-1")

    corrupt_values: tuple[object, ...] = (b"\xde\xad\xbe\xef", "{not-json", "[1, 2]")
    for bad_metadata in corrupt_values:
        token, _ = store.begin_challenge("registration", "user-1", now=100)
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        store._conn().execute(
            "UPDATE passkey_challenges SET metadata_json = ? WHERE token_hash = ?",
            (bad_metadata, token_hash),
        )
        store._conn().commit()
        assert store.consume_challenge(token, "registration", now=101) is None


def test_close_handles_memory_and_file_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both memory and file stores release their real SQLite handle and tolerate repeat close."""
    for location in (":memory:", str(tmp_path / "auth.db")):
        with observe_connections(monkeypatch) as connections:
            store = PasskeyStore(location)
            store.begin_challenge("registration", "user-1", now=100)
            assert len(connections) == 1
            assert connections[0].execute("SELECT 1").fetchone()[0] == 1
            store.close()
            assert_connections_closed(connections)
            store.close()
            assert_connections_closed(connections)


def test_delete_with_keep_minimum_refuses_the_last_owned_passkey() -> None:
    """``keep_minimum`` refuses a deletion below the floor and ignores foreign credentials."""
    store = PasskeyStore()
    _add(store, b"only")
    _add(store, b"foreign", user_id="user-2")

    assert store.delete_credential("user-1", b"foreign", keep_minimum=1) is False
    with pytest.raises(ValueError, match="last remaining passkey"):
        store.delete_credential("user-1", b"only", keep_minimum=1)
    assert store.get_credential(b"only") is not None

    _add(store, b"second", now=200)
    assert store.delete_credential("user-1", b"only", keep_minimum=1) is True
    assert [item.credential_id for item in store.list_credentials("user-1")] == [b"second"]
    assert store.get_credential(b"foreign") is not None


def test_delete_and_revoke_reports_misses_and_rolls_back_a_failing_hook() -> None:
    """A missed delete changes nothing, and a failing in-transaction hook keeps the passkey."""
    store = PasskeyStore()
    _add(store, b"first")
    _add(store, b"second", now=200)
    _add(store, b"foreign", user_id="user-2")
    seen_epochs: list[int | None] = []

    def _failing_hook(conn: sqlite3.Connection, epoch: int | None) -> None:
        """Fail after the delete, as a security-notice enqueue error would."""
        raise RuntimeError("notice enqueue failed")

    def _recording_hook(conn: sqlite3.Connection, epoch: int | None) -> None:
        """Record the epoch the store hands to its in-transaction hook."""
        assert conn.in_transaction
        seen_epochs.append(epoch)

    assert store.delete_credential_and_revoke("user-1", b"foreign", keep_minimum=1) == (
        False,
        None,
    )
    assert store.delete_credential_and_revoke("user-1", b"missing") == (False, None)
    with pytest.raises(RuntimeError, match="notice enqueue failed"):
        store.delete_credential_and_revoke("user-1", b"first", in_tx_hook=_failing_hook)
    assert store.get_credential(b"first") is not None

    # No users table in a bare passkey store, so the security epoch is reported as None.
    assert store.delete_credential_and_revoke(
        "user-1", b"first", keep_minimum=1, in_tx_hook=_recording_hook
    ) == (True, None)
    assert seen_epochs == [None]
    with pytest.raises(ValueError, match="last remaining passkey"):
        store.delete_credential_and_revoke("user-1", b"second", keep_minimum=1)
    assert store.delete_credential_and_revoke("user-1", b"second") == (True, None)
    assert store.list_credentials("user-1") == []
    assert store.get_credential(b"foreign") is not None
