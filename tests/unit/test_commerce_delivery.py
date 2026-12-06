# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery Unit Tests
"""Contract, configuration, byte-range, and merge guards for paid delivery."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from fluctara.api.v1 import order_delivery as delivery_api
from fluctara.commerce.delivery import (
    CommerceDelivery,
    DeliveryRangeError,
    DeliverySlice,
    DeliveryUnavailableError,
)
from fluctara.commerce.store import CommerceStore
from fluctara.config import commerce_asset_root
from fluctara.contracts.commerce_delivery import (
    AssetPassport,
    ByteRange,
    DeliveryState,
    DeliveryTicket,
)

NOW = datetime(2026, 8, 9, tzinfo=UTC)


def _passport() -> AssetPassport:
    return AssetPassport(
        asset_id="asset-focus",
        programme_id="programme-focus",
        programme_version="1.0.0",
        role="source_master",
        artifact_sha256="a" * 64,
        media_type="audio/flac",
        byte_length=100,
    )


def test_delivery_contracts_fail_closed() -> None:
    with pytest.raises(ValidationError, match="must not precede"):
        ByteRange(start=5, end=4)
    with pytest.raises(ValidationError, match="UTC offset"):
        DeliveryTicket(
            delivery_id="delivery-one",
            entitlement_id="entitlement-one",
            asset=_passport(),
            state=DeliveryState.ACTIVE,
            request_count=0,
            served_ranges=(),
            expires_at=datetime(2026, 8, 9),
            created_at=NOW,
            updated_at=NOW,
        )


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, (0, 99)),
        ("bytes=0-9", (0, 9)),
        ("bytes=90-", (90, 99)),
        ("bytes=-10", (90, 99)),
        ("bytes=95-999", (95, 99)),
    ],
)
def test_single_range_parsing(header: str | None, expected: tuple[int, int]) -> None:
    assert CommerceDelivery._range(header, 100) == expected


@pytest.mark.parametrize(
    "header",
    ["items=0-1", "bytes=", "bytes=0-1,3-4", "bytes=-0", "bytes=100-", "bytes=9-4"],
)
def test_invalid_or_multiple_ranges_are_rejected(header: str) -> None:
    with pytest.raises(DeliveryRangeError):
        CommerceDelivery._range(header, 100)


def test_ranges_merge_only_when_overlapping_or_contiguous() -> None:
    merged = CommerceDelivery._merge_ranges(
        (
            ByteRange(start=10, end=19),
            ByteRange(start=0, end=4),
            ByteRange(start=5, end=9),
            ByteRange(start=30, end=39),
            ByteRange(start=35, end=49),
        )
    )
    assert merged == (ByteRange(start=0, end=19), ByteRange(start=30, end=49))


def test_asset_root_requires_absolute_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FLUCTARA_COMMERCE_ASSET_ROOT", raising=False)
    assert commerce_asset_root() is None
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", "relative/assets")
    with pytest.raises(RuntimeError, match="absolute"):
        commerce_asset_root()
    monkeypatch.setenv("FLUCTARA_COMMERCE_ASSET_ROOT", str(tmp_path))
    assert commerce_asset_root() == tmp_path.resolve()


def test_known_media_extensions_and_safe_fallback() -> None:
    assert CommerceDelivery._extension("audio/flac") == ".flac"
    assert CommerceDelivery._extension("application/octet-stream") == ".bin"


def _service(root: Path | None) -> CommerceDelivery:
    return CommerceDelivery(
        Session(),
        store=cast(CommerceStore, None),
        token_key=b"delivery-unit-key-material-at-least-32",
        asset_root=root,
    )


def test_delivery_service_and_route_configuration_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        CommerceDelivery(
            Session(),
            store=cast(CommerceStore, None),
            token_key=b"short",
            asset_root=None,
        )
    monkeypatch.delenv("FLUCTARA_COMMERCE_OWNER_ID", raising=False)
    with pytest.raises(HTTPException) as owner_error:
        delivery_api._merchant_id()
    assert owner_error.value.status_code == 503
    monkeypatch.delenv("FLUCTARA_COMMERCE_TOKEN_SECRET", raising=False)
    with pytest.raises(HTTPException) as token_error:
        delivery_api._delivery(Session())
    assert token_error.value.status_code == 503


def test_asset_custody_rejects_absence_length_digest_and_truncation(tmp_path: Path) -> None:
    asset = _passport()
    with pytest.raises(DeliveryUnavailableError, match="not configured"):
        _service(None)._verified_path(asset)
    service = _service(tmp_path)
    with pytest.raises(DeliveryUnavailableError, match="unavailable"):
        service._verified_path(asset)
    path = tmp_path / asset.artifact_sha256[:2] / asset.artifact_sha256
    path.parent.mkdir(parents=True)
    path.write_bytes(b"short")
    with pytest.raises(DeliveryUnavailableError, match="byte length"):
        service._verified_path(asset)
    path.write_bytes(b"x" * asset.byte_length)
    with pytest.raises(DeliveryUnavailableError, match="digest"):
        service._verified_path(asset)

    truncated = DeliverySlice(
        merchant_id="merchant",
        delivery_id="delivery",
        path=path,
        start=0,
        end=asset.byte_length,
        total=asset.byte_length + 1,
        media_type=asset.media_type,
        filename="asset.flac",
        artifact_sha256=asset.artifact_sha256,
    )
    with pytest.raises(DeliveryUnavailableError, match="ended"):
        list(service.iter_bytes(truncated))
