# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Private Object Delivery
"""Integrity-gated S3-compatible authorisation for purchased media objects."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from fluctara.contracts.purchase_access import PurchaseAsset

_REGION_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_MAX_AUTHORIZATION_SECONDS = 900


def validate_s3_endpoint_origin(endpoint_url: str) -> tuple[str, bool]:
    """Validate an S3-compatible endpoint origin and return ``(origin, is_loopback)``.

    Remote origins must use ``https`` on the default TLS port (``None`` or ``443``).
    Loopback test origins (``127.0.0.1`` or ``localhost``) must use ``http``.
    Embedded credentials, non-root paths, query strings, and URL fragments are
    refused across both commerce delivery and portable recovery export.

    Parameters
    ----------
    endpoint_url : str
        Configured S3-compatible endpoint URL.

    Returns
    -------
    tuple[str, bool]
        Normalised origin without a trailing slash, and ``True`` when loopback.

    Raises
    ------
    ValueError
        If ``endpoint_url`` is not a safe HTTPS origin or loopback HTTP test origin.
    """
    parsed = urlparse(endpoint_url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(
            "object-storage endpoint is not a valid HTTPS or loopback-test origin"
        ) from exc
    hostname = parsed.hostname
    is_loopback = hostname in _LOOPBACK_HOSTS
    scheme_ok = (
        parsed.scheme == "http"
        if is_loopback
        else (parsed.scheme == "https" and port in {None, 443})
    )
    if (
        hostname is None
        or not scheme_ok
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("object-storage endpoint is not a valid HTTPS or loopback-test origin")
    return endpoint_url.rstrip("/"), is_loopback


class ObjectStorageError(RuntimeError):
    """Base class for private object-delivery failures."""


class ObjectStorageUnavailable(ObjectStorageError):
    """The private origin could not provide authoritative object metadata."""


class ObjectStorageIntegrityError(ObjectStorageError):
    """Stored object metadata does not match the purchased asset passport."""


@dataclass(frozen=True)
class ObjectStorageSettings:
    """Validated runtime settings for one private S3-compatible bucket."""

    endpoint_url: str
    region: str
    bucket: str
    prefix: str
    access_key: str
    secret_key: str
    authorization_seconds: int = 300

    def __post_init__(self) -> None:
        """Validate the settings and normalise ``prefix`` without its outer slashes.

        Raises
        ------
        ValueError
            For a region that is not a lowercase provider-neutral identifier, an endpoint origin
            :func:`validate_s3_endpoint_origin` refuses, an empty or over-long bucket, an empty
            prefix or one with a ``..`` segment, missing credentials, or a signing lifetime outside
            60 to 900 seconds.
        """
        if _REGION_PATTERN.fullmatch(self.region) is None:
            raise ValueError(
                "object-storage region must be a lowercase provider-neutral identifier"
            )
        validate_s3_endpoint_origin(self.endpoint_url)
        if not self.bucket or len(self.bucket) > 63:
            raise ValueError("object-storage bucket is invalid")
        normalized_prefix = self.prefix.strip("/")
        if not normalized_prefix or ".." in normalized_prefix.split("/"):
            raise ValueError("object-storage prefix is invalid")
        object.__setattr__(self, "prefix", normalized_prefix)
        if not self.access_key or not self.secret_key:
            raise ValueError("object-storage credentials are not configured")
        if not 60 <= self.authorization_seconds <= _MAX_AUTHORIZATION_SECONDS:
            raise ValueError("object-storage authorization must last 60..900 seconds")


@dataclass(frozen=True)
class ObjectAuthorization:
    """Short-lived signed GET request for one verified private object."""

    url: str
    expires_at: datetime


class PrivateObjectDelivery:
    """Verify private object metadata before issuing a bounded signed GET URL."""

    def __init__(self, settings: ObjectStorageSettings) -> None:
        """Create the S3 client for ``settings``.

        The client signs with SigV4 and never signs payloads. It uses path-style addressing only for
        a local endpoint, makes one attempt, and times out after three seconds. boto3 is imported
        here, so surfaces without private delivery run without the object-storage extra.
        """
        # S3 support is optional for application surfaces that do not configure
        # private delivery. Import the adapter only when this concrete runtime
        # is constructed so the API server can start without the object-storage
        # extra installed.
        import boto3
        from botocore.client import Config
        from botocore.exceptions import BotoCoreError, ClientError

        self._settings = settings
        self._storage_errors = (BotoCoreError, ClientError)
        origin, local_endpoint = validate_s3_endpoint_origin(settings.endpoint_url)
        self._client: Any = boto3.client(
            "s3",
            region_name=settings.region,
            endpoint_url=origin,
            aws_access_key_id=settings.access_key,
            aws_secret_access_key=settings.secret_key,
            config=Config(
                signature_version="s3v4",
                s3={
                    "addressing_style": "path" if local_endpoint else "virtual",
                    "payload_signing_enabled": False,
                },
                retries={"max_attempts": 1, "mode": "standard"},
                connect_timeout=3,
                read_timeout=3,
            ),
        )

    def authorize(
        self,
        asset: PurchaseAsset,
        *,
        access_expires_at: datetime,
        now: datetime | None = None,
    ) -> ObjectAuthorization:
        """Verify metadata and sign a GET that cannot outlive purchase access."""
        issued_at = _utc(now or datetime.now(UTC))
        remaining_seconds = int((_utc(access_expires_at) - issued_at).total_seconds())
        if remaining_seconds <= 0:
            raise ObjectStorageUnavailable("purchase access window has expired")
        key = self.object_key(asset.artifact_sha256)
        try:
            metadata = self._client.head_object(Bucket=self._settings.bucket, Key=key)
        except self._storage_errors as exc:
            raise ObjectStorageUnavailable("private object metadata is unavailable") from exc
        stored_digest = metadata.get("Metadata", {}).get("sha256")
        stored_length = metadata.get("ContentLength")
        stored_type = metadata.get("ContentType")
        if (
            stored_digest != asset.artifact_sha256
            or stored_length != asset.byte_length
            or stored_type != asset.media_type
        ):
            raise ObjectStorageIntegrityError("private object metadata does not match the asset")
        authorization_seconds = min(
            self._settings.authorization_seconds,
            remaining_seconds,
        )
        url = self._client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self._settings.bucket,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{asset.asset_id}"',
                "ResponseContentType": asset.media_type,
            },
            ExpiresIn=authorization_seconds,
            HttpMethod="GET",
        )
        return ObjectAuthorization(
            url=url,
            expires_at=issued_at + timedelta(seconds=authorization_seconds),
        )

    def object_key(self, digest: str) -> str:
        """Return the non-enumerable content-addressed key for a validated digest."""
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ValueError("object digest must be lowercase SHA-256")
        return f"{self._settings.prefix}/{digest[:2]}/{digest}"


def _utc(value: datetime) -> datetime:
    """Treat naive storage timestamps as UTC and convert aware timestamps to UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
