# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Private Object Delivery Tests
"""Real-HTTP S3 signing and exact private-object metadata checks."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest

from fluctara.commerce.object_storage import (
    ObjectStorageIntegrityError,
    ObjectStorageSettings,
    ObjectStorageUnavailable,
    PrivateObjectDelivery,
    validate_s3_endpoint_origin,
)
from fluctara.contracts.purchase_access import PurchaseAsset

REPO_ROOT = Path(__file__).resolve().parents[2]
DIGEST = "a" * 64
ASSET = PurchaseAsset(
    asset_id="asset-focus-flac",
    artifact_sha256=DIGEST,
    byte_length=1024,
    media_type="audio/flac",
)


class _ObjectHandler(BaseHTTPRequestHandler):
    digest = DIGEST
    length = 1024
    media_type = "audio/flac"
    status = 200
    seen_path = ""
    seen_authorization = ""

    def do_HEAD(self) -> None:
        type(self).seen_path = self.path
        type(self).seen_authorization = self.headers.get("Authorization", "")
        self.send_response(type(self).status)
        if type(self).status == 200:
            self.send_header("Content-Length", str(type(self).length))
            self.send_header("Content-Type", type(self).media_type)
            self.send_header("x-amz-meta-sha256", type(self).digest)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        del format, args


@contextmanager
def object_origin() -> Iterator[str]:
    _ObjectHandler.digest = DIGEST
    _ObjectHandler.length = 1024
    _ObjectHandler.media_type = "audio/flac"
    _ObjectHandler.status = 200
    _ObjectHandler.seen_path = ""
    _ObjectHandler.seen_authorization = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ObjectHandler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        host, port = cast(tuple[str, int], server.server_address)
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def settings(endpoint: str) -> ObjectStorageSettings:
    return ObjectStorageSettings(
        endpoint_url=endpoint,
        region="eu-central-1",
        bucket="fluctara-private",
        prefix="paid/v1",
        access_key="access-key",
        secret_key="secret-key-material",
        authorization_seconds=300,
    )


def test_private_object_delivery_uses_real_signed_head_and_bounded_get() -> None:
    with object_origin() as endpoint:
        delivery = PrivateObjectDelivery(settings(endpoint))
        now = datetime(2026, 8, 26, 16, tzinfo=UTC)
        issued = delivery.authorize(
            ASSET,
            now=now,
            access_expires_at=now + timedelta(days=90),
        )

    parsed = urlparse(issued.url)
    query = parse_qs(parsed.query)
    assert _ObjectHandler.seen_path == f"/fluctara-private/paid/v1/aa/{DIGEST}"
    assert _ObjectHandler.seen_authorization.startswith("AWS4-HMAC-SHA256 Credential=access-key/")
    assert parsed.path == f"/fluctara-private/paid/v1/aa/{DIGEST}"
    assert query["X-Amz-Expires"] == ["300"]
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert issued.expires_at == datetime(2026, 8, 26, 16, 5, tzinfo=UTC)


def test_private_object_authorization_cannot_outlive_purchase_access() -> None:
    with object_origin() as endpoint:
        delivery = PrivateObjectDelivery(settings(endpoint))
        now = datetime(2026, 8, 26, 16, tzinfo=UTC)
        issued = delivery.authorize(
            ASSET,
            now=now,
            access_expires_at=now + timedelta(seconds=45),
        )

    assert parse_qs(urlparse(issued.url).query)["X-Amz-Expires"] == ["45"]
    assert issued.expires_at == now + timedelta(seconds=45)

    with (
        object_origin() as endpoint,
        pytest.raises(ObjectStorageUnavailable, match="access window"),
    ):
        PrivateObjectDelivery(settings(endpoint)).authorize(
            ASSET,
            now=now,
            access_expires_at=now,
        )


def test_private_object_delivery_rejects_digest_drift() -> None:
    with object_origin() as endpoint:
        _ObjectHandler.digest = "b" * 64
        with pytest.raises(ObjectStorageIntegrityError, match="does not match"):
            PrivateObjectDelivery(settings(endpoint)).authorize(
                ASSET, access_expires_at=datetime.now(UTC) + timedelta(days=90)
            )


def test_private_object_delivery_rejects_length_drift() -> None:
    with object_origin() as endpoint:
        _ObjectHandler.length = 1025
        with pytest.raises(ObjectStorageIntegrityError, match="does not match"):
            PrivateObjectDelivery(settings(endpoint)).authorize(
                ASSET, access_expires_at=datetime.now(UTC) + timedelta(days=90)
            )


def test_private_object_delivery_rejects_media_type_drift() -> None:
    with object_origin() as endpoint:
        _ObjectHandler.media_type = "application/octet-stream"
        with pytest.raises(ObjectStorageIntegrityError, match="does not match"):
            PrivateObjectDelivery(settings(endpoint)).authorize(
                ASSET, access_expires_at=datetime.now(UTC) + timedelta(days=90)
            )


def test_private_object_delivery_maps_real_origin_failure_to_unavailable() -> None:
    with object_origin() as endpoint:
        _ObjectHandler.status = 503
        with pytest.raises(ObjectStorageUnavailable, match="metadata is unavailable"):
            PrivateObjectDelivery(settings(endpoint)).authorize(
                ASSET, access_expires_at=datetime.now(UTC) + timedelta(days=90)
            )


def test_object_key_rejects_non_sha256_identity() -> None:
    with object_origin() as endpoint:
        delivery = PrivateObjectDelivery(settings(endpoint))
        with pytest.raises(ValueError, match="lowercase SHA-256"):
            delivery.object_key("A" * 64)


def test_settings_accept_provider_neutral_https_origins_and_normalize_prefix() -> None:
    for origin in (
        "https://s3.eu-central-1.example.invalid/",
        "https://objects.example.com:443",
    ):
        base = settings(origin)
        value = ObjectStorageSettings(**{**base.__dict__, "prefix": "/paid/v1/"})
        assert value.prefix == "paid/v1"

    for valid_region in ("eu-central-1", "auto", "fsn1", "us_east_1"):
        accepted = ObjectStorageSettings(
            **{
                **settings("https://s3.eu-central-1.example.invalid").__dict__,
                "region": valid_region,
            }
        )
        assert accepted.region == valid_region


@pytest.mark.parametrize(
    "bad_region",
    ("", "EU-Central-1", "-leading", "_leading", "has space", "eu.central", "a" * 64),
)
def test_settings_reject_malformed_region_tokens(bad_region: str) -> None:
    with pytest.raises(ValueError, match="provider-neutral identifier"):
        ObjectStorageSettings(
            **{**settings("http://localhost:9000").__dict__, "region": bad_region}
        )


def test_shared_endpoint_validator_accepts_https_and_loopback_http_only() -> None:
    assert validate_s3_endpoint_origin("https://s3.eu-central-1.example.invalid/") == (
        "https://s3.eu-central-1.example.invalid",
        False,
    )
    assert validate_s3_endpoint_origin("http://127.0.0.1:9000/") == (
        "http://127.0.0.1:9000",
        True,
    )
    assert validate_s3_endpoint_origin("http://localhost:9000") == (
        "http://localhost:9000",
        True,
    )


@pytest.mark.parametrize(
    "bad_endpoint",
    (
        "http://s3.eu-central-1.example.invalid",
        "ftp://s3.eu-central-1.example.invalid",
        "https:///path",
        "https://s3.eu-central-1.example.invalid:8443",
        "https://s3.eu-central-1.example.invalid:99999",
        "https://user@s3.eu-central-1.example.invalid",
        "https://user:pass@s3.eu-central-1.example.invalid",
        "https://s3.eu-central-1.example.invalid/subpath",
        "https://s3.eu-central-1.example.invalid/?query=1",
        "https://s3.eu-central-1.example.invalid/#fragment",
        "https://localhost:9000",
        "https://127.0.0.1:9000",
    ),
)
def test_settings_reject_unsafe_endpoints(bad_endpoint: str) -> None:
    with pytest.raises(ValueError, match="valid HTTPS or loopback-test origin"):
        settings(bad_endpoint)


def test_object_storage_source_is_provider_neutral_and_shared_with_recovery() -> None:
    for rel in ("src/fluctara/commerce/object_storage.py", "pyproject.toml"):
        source = (REPO_ROOT / rel).read_text(encoding="utf-8").lower()
        for retired in ("your-objectstorage", "hetzner"):
            assert retired not in source, f"{retired} must not appear in {rel}"

    recovery_source = (REPO_ROOT / "src/fluctara/ops/recovery_sources.py").read_text(
        encoding="utf-8"
    )
    assert "validate_s3_endpoint_origin" in recovery_source
    assert "urlparse" not in recovery_source


def test_settings_reject_invalid_bucket() -> None:
    with pytest.raises(ValueError, match="bucket"):
        ObjectStorageSettings(**{**settings("http://localhost:9000").__dict__, "bucket": ""})


def test_settings_reject_unsafe_prefix() -> None:
    with pytest.raises(ValueError, match="prefix"):
        ObjectStorageSettings(**{**settings("http://localhost:9000").__dict__, "prefix": "../paid"})


def test_settings_reject_missing_credentials() -> None:
    with pytest.raises(ValueError, match="credentials"):
        ObjectStorageSettings(**{**settings("http://localhost:9000").__dict__, "access_key": ""})


def test_settings_reject_short_authorization() -> None:
    with pytest.raises(ValueError, match="60..900"):
        ObjectStorageSettings(
            **{**settings("http://localhost:9000").__dict__, "authorization_seconds": 59}
        )


def test_settings_reject_long_authorization() -> None:
    with pytest.raises(ValueError, match="60..900"):
        ObjectStorageSettings(
            **{**settings("http://localhost:9000").__dict__, "authorization_seconds": 901}
        )
