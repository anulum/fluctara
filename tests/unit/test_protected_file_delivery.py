# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protected Filesystem Purchase Delivery Tests
"""Integrity, signed-ticket, expiry, and byte-range coverage for guest files."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from fluctara.commerce import protected_file_delivery as delivery_module
from fluctara.commerce.protected_file_delivery import (
    AUTHORIZATION_LIFETIME,
    ProtectedFileDelivery,
    ProtectedFileGone,
    ProtectedFileNotFound,
    ProtectedFileRangeError,
    ProtectedFileUnavailable,
)
from fluctara.contracts.purchase_access import PurchaseAsset

KEY = b"protected-file-test-key-at-least-32-bytes"
SETTLED_LATER_NS = 10_000_000_000
"""Clock offset that makes a file written by the test older than one timestamp tick."""
NOW = datetime(2026, 8, 31, tzinfo=UTC)
ACCESS_END = NOW + timedelta(days=90)


def _asset(contents: bytes) -> PurchaseAsset:
    return PurchaseAsset(
        asset_id="session-flac",
        artifact_sha256=hashlib.sha256(contents).hexdigest(),
        byte_length=len(contents),
        media_type="audio/flac",
    )


def _delivery(
    tmp_path: Path, contents: bytes = b"0123456789"
) -> tuple[ProtectedFileDelivery, PurchaseAsset, Path]:
    asset = _asset(contents)
    path = tmp_path / asset.artifact_sha256[:2] / asset.artifact_sha256
    path.parent.mkdir()
    path.write_bytes(contents)
    return (
        ProtectedFileDelivery(
            root=tmp_path,
            token_key=KEY,
            download_base_url="https://api.fluctara.test/downloads/",
        ),
        asset,
        path,
    )


def _signed(payload: bytes) -> str:
    signature = hmac.new(KEY, b"purchase-file\0" + payload, hashlib.sha256).digest()

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    return f"{encode(payload)}.{encode(signature)}"


def test_authorization_opens_whole_and_partial_files_without_buffering(tmp_path: Path) -> None:
    delivery, asset, _ = _delivery(tmp_path)
    authorization = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    )
    assert authorization.expires_at == NOW + AUTHORIZATION_LIFETIME
    assert authorization.url.startswith("https://api.fluctara.test/downloads/")

    token = authorization.url.rsplit("/", 1)[1]
    ticket = delivery.inspect(token, now=NOW + timedelta(minutes=1))
    whole = delivery.open(ticket, asset, None)
    assert whole.filename == "session-flac.flac"
    assert whole.length == asset.byte_length
    assert b"".join(delivery.iter_bytes(whole)) == b"0123456789"

    partial = delivery.open(ticket, asset, "bytes=2-5")
    assert (partial.start, partial.end, partial.length) == (2, 5, 4)
    assert b"".join(delivery.iter_bytes(partial)) == b"2345"
    suffix = delivery.open(ticket, asset, "bytes=-3")
    assert b"".join(delivery.iter_bytes(suffix)) == b"789"
    open_ended = delivery.open(ticket, asset, "bytes=7-")
    assert b"".join(delivery.iter_bytes(open_ended)) == b"789"


def test_authorization_is_clamped_to_access_window_and_refuses_expired_access(
    tmp_path: Path,
) -> None:
    delivery, asset, _ = _delivery(tmp_path)
    access_end = NOW + timedelta(minutes=15)

    authorization = delivery.authorize(
        "merchant",
        "purchase",
        asset,
        now=NOW,
        access_expires_at=access_end,
    )

    assert authorization.expires_at == access_end
    with pytest.raises(ProtectedFileGone, match="access window"):
        delivery.authorize(
            "merchant",
            "purchase",
            asset,
            now=access_end,
            access_expires_at=access_end,
        )


def _settled_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(delivery_module, "_clock_ns", lambda: time.time_ns() + SETTLED_LATER_NS)


def test_verified_unchanged_file_is_not_rehashed_and_mp4_keeps_its_extension(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settled_clock(monkeypatch)
    delivery, asset, _ = _delivery(tmp_path)
    counted_sha256 = Mock(wraps=hashlib.sha256)
    monkeypatch.setattr(hashlib, "sha256", counted_sha256)
    authorization = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    )
    ticket = delivery.inspect(authorization.url.rsplit("/", 1)[1], now=NOW)
    calls_before_open = counted_sha256.call_count

    item = delivery.open(ticket, asset.model_copy(update={"media_type": "video/mp4"}), None)

    assert counted_sha256.call_count == calls_before_open
    assert item.filename == "session-flac.mp4"


def test_same_length_mutation_invalidates_cached_integrity(tmp_path: Path) -> None:
    delivery, asset, path = _delivery(tmp_path)
    authorization = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    )
    ticket = delivery.inspect(authorization.url.rsplit("/", 1)[1], now=NOW)
    path.write_bytes(b"abcdefghij")

    with pytest.raises(ProtectedFileUnavailable, match="digest"):
        delivery.open(ticket, asset, None)


def test_symlink_escape_and_non_regular_custody_are_refused(tmp_path: Path) -> None:
    contents = b"immutable"
    asset = _asset(contents)
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / asset.artifact_sha256).write_bytes(contents)
    (root / asset.artifact_sha256[:2]).symlink_to(outside, target_is_directory=True)
    delivery = ProtectedFileDelivery(
        root=root,
        token_key=KEY,
        download_base_url="https://api.fluctara.test/downloads/",
    )

    with pytest.raises(ProtectedFileUnavailable, match="unavailable"):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)

    escaped = root / asset.artifact_sha256[:2]
    escaped.unlink()
    escaped.mkdir()
    (escaped / asset.artifact_sha256).mkdir()
    with pytest.raises(ProtectedFileUnavailable, match="unavailable"):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)


@pytest.mark.parametrize("failure", ["second_missing", "missing", "length", "changed"])
def test_custody_changes_during_digest_verification_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    delivery, asset, path = _delivery(tmp_path)
    original_identity = delivery._file_identity
    calls = 0

    def changing_identity(candidate: Path, digest: str) -> tuple[int, int, int, int, int, str]:
        nonlocal calls
        calls += 1
        if calls == 2 and failure == "second_missing":
            candidate.unlink()
        if calls == 2 and failure == "length":
            candidate.write_bytes(b"short")
        if calls == 3 and failure == "missing":
            candidate.unlink()
        if calls == 3 and failure == "changed":
            before = candidate.stat()
            candidate.write_bytes(path.read_bytes())
            # Inside one timestamp tick the rewrite could keep every stat field; move mtime.
            os.utime(candidate, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        return original_identity(candidate, digest)

    monkeypatch.setattr(delivery, "_file_identity", changing_identity)
    message = "length" if failure == "length" else "changed|unavailable"
    with pytest.raises(ProtectedFileUnavailable, match=message):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)


def test_a_file_changed_within_the_last_tick_is_hashed_on_every_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivery, asset, _ = _delivery(tmp_path)
    counted_sha256 = Mock(wraps=hashlib.sha256)
    monkeypatch.setattr(hashlib, "sha256", counted_sha256)

    def hashes_per_authorization() -> int:
        before = counted_sha256.call_count
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)
        return counted_sha256.call_count - before

    # Fresh: every request hashes the file again, and no verdict is kept.
    assert hashes_per_authorization() == hashes_per_authorization()
    assert len(delivery._integrity_cache) == 0

    _settled_clock(monkeypatch)
    verified = hashes_per_authorization()
    cached = hashes_per_authorization()
    assert len(delivery._integrity_cache) == 1
    assert cached == verified - 1  # only the file's hash is saved; the ticket is signed anew


def test_integrity_cache_evicts_oldest_verified_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settled_clock(monkeypatch)
    delivery = ProtectedFileDelivery(
        root=tmp_path,
        token_key=KEY,
        download_base_url="https://api.fluctara.test/downloads/",
    )
    for index in range(257):
        contents = index.to_bytes(2, "big")
        asset = _asset(contents).model_copy(update={"asset_id": f"asset-{index}"})
        path = tmp_path / asset.artifact_sha256[:2] / asset.artifact_sha256
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(contents)
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)

    assert len(delivery._integrity_cache) == 256


def test_ticket_authentication_expiry_and_asset_binding_fail_closed(tmp_path: Path) -> None:
    delivery, asset, _ = _delivery(tmp_path)
    authorization = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    )
    token = authorization.url.rsplit("/", 1)[1]

    with pytest.raises(ProtectedFileNotFound, match="not found"):
        delivery.inspect("not-a-ticket", now=NOW)
    with pytest.raises(ProtectedFileNotFound, match="not found"):
        delivery.inspect(token[:-1] + ("A" if token[-1] != "A" else "B"), now=NOW)
    with pytest.raises(ProtectedFileGone, match="expired"):
        delivery.inspect(token, now=authorization.expires_at)

    ticket = delivery.inspect(token, now=NOW)
    foreign = asset.model_copy(update={"asset_id": "foreign"})
    with pytest.raises(ProtectedFileNotFound, match="not found"):
        delivery.open(ticket, foreign, None)


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        json.dumps({"v": 1}).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": "not-an-integer",
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": 2,
            }
        ).encode(),
        json.dumps(
            {
                "asset": None,
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": True,
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "p" * 129,
                "sha256": "a" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": None,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "A" * 64,
                "v": 1,
            }
        ).encode(),
        json.dumps(
            {
                "asset": "asset",
                "expires": int((NOW + timedelta(hours=1)).timestamp()),
                "merchant": "merchant",
                "purchase": "purchase",
                "sha256": "a" * 64,
                "v": True,
            }
        ).encode(),
    ],
)
def test_authenticated_malformed_ticket_payload_is_still_refused(
    tmp_path: Path, payload: bytes
) -> None:
    delivery, _, _ = _delivery(tmp_path)
    with pytest.raises(ProtectedFileNotFound, match="not found"):
        delivery.inspect(_signed(payload), now=NOW)


@pytest.mark.parametrize(
    "value,message",
    [
        ("bytes=-", "invalid single"),
        ("items=0-1", "invalid single"),
        ("bytes=-0", "invalid suffix"),
        ("bytes=10-", "starts beyond"),
        ("bytes=5-4", "end precedes"),
    ],
)
def test_invalid_ranges_are_refused(tmp_path: Path, value: str, message: str) -> None:
    delivery, asset, _ = _delivery(tmp_path)
    token = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    ).url.rsplit("/", 1)[1]
    ticket = delivery.inspect(token, now=NOW)
    with pytest.raises(ProtectedFileRangeError, match=message):
        delivery.open(ticket, asset, value)


def test_custody_absence_length_digest_and_midstream_truncation_are_refused(
    tmp_path: Path,
) -> None:
    delivery, asset, path = _delivery(tmp_path)
    path.unlink()
    with pytest.raises(ProtectedFileUnavailable, match="unavailable"):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)

    path.write_bytes(b"short")
    with pytest.raises(ProtectedFileUnavailable, match="length"):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)

    path.write_bytes(b"abcdefghij")
    with pytest.raises(ProtectedFileUnavailable, match="digest"):
        delivery.authorize("merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END)

    path.write_bytes(b"0123456789")
    token = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    ).url.rsplit("/", 1)[1]
    item = delivery.open(delivery.inspect(token, now=NOW), asset, None)
    path.write_bytes(b"")
    with pytest.raises(ProtectedFileUnavailable, match="ended before"):
        b"".join(delivery.iter_bytes(item))


def test_constructor_rejects_unsafe_inputs_and_accepts_local_http(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        ProtectedFileDelivery(
            root=tmp_path,
            token_key=b"short",
            download_base_url="https://api.fluctara.test/downloads/",
        )
    with pytest.raises(ValueError, match="absolute"):
        ProtectedFileDelivery(
            root=Path("relative"),
            token_key=KEY,
            download_base_url="https://api.fluctara.test/downloads/",
        )
    with pytest.raises(ValueError, match="HTTPS directory"):
        ProtectedFileDelivery(
            root=tmp_path,
            token_key=KEY,
            download_base_url="http://example.test/downloads",
        )
    delivery = ProtectedFileDelivery(
        root=tmp_path,
        token_key=KEY,
        download_base_url="http://localhost:8000/downloads/",
    )
    asset = _asset(b"x")
    path = tmp_path / asset.artifact_sha256[:2] / asset.artifact_sha256
    path.parent.mkdir()
    path.write_bytes(b"x")
    token = delivery.authorize(
        "merchant", "purchase", asset, now=NOW, access_expires_at=ACCESS_END
    ).url.rsplit("/", 1)[1]
    ticket = delivery.inspect(token, now=NOW.replace(tzinfo=None))
    unknown = asset.model_copy(update={"media_type": "application/octet-stream"})
    assert delivery.open(ticket, unknown, None).filename.endswith(".bin")
