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
from typing import cast
from urllib.parse import parse_qs, urlparse

import pytest

from fluctara.commerce.object_storage import (
    ObjectStorageIntegrityError,
    ObjectStorageSettings,
    ObjectStorageUnavailable,
    PrivateObjectDelivery,
)
from fluctara.contracts.purchase_access import PurchaseAsset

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
        region="fsn1",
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


def test_settings_accept_exact_hetzner_origin_and_normalize_prefix() -> None:
    value = settings("https://fsn1.your-objectstorage.com/")
    value = ObjectStorageSettings(**{**value.__dict__, "prefix": "/paid/v1/"})
    assert value.prefix == "paid/v1"


def test_settings_reject_unknown_region() -> None:
    with pytest.raises(ValueError, match="supported Hetzner"):
        ObjectStorageSettings(**{**settings("http://localhost:9000").__dict__, "region": "other"})


def test_settings_reject_noncanonical_remote_origin() -> None:
    with pytest.raises(ValueError, match="exact Hetzner"):
        settings("https://example.com")


def test_settings_reject_remote_nonstandard_port() -> None:
    with pytest.raises(ValueError, match="exact Hetzner"):
        settings("https://fsn1.your-objectstorage.com:8443")


def test_settings_reject_endpoint_credentials() -> None:
    with pytest.raises(ValueError, match="exact Hetzner"):
        settings("https://user@example.com")


def test_settings_reject_endpoint_path_query_and_fragment() -> None:
    with pytest.raises(ValueError, match="exact Hetzner"):
        settings("https://fsn1.your-objectstorage.com/path?query=1#fragment")


def test_settings_reject_https_local_test_origin() -> None:
    with pytest.raises(ValueError, match="local-test"):
        settings("https://localhost:9000")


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
