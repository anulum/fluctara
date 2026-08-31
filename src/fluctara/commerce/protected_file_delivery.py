# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protected Filesystem Purchase Delivery
"""Short-lived signed guest tickets over digest-addressed local custody."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from fluctara.contracts.purchase_access import PurchaseAsset

AUTHORIZATION_LIFETIME = timedelta(hours=2)
CHUNK_SIZE = 256 * 1024
_RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")
_TOKEN_VERSION = 1


class ProtectedFileError(RuntimeError):
    """Base error for protected filesystem delivery."""


class ProtectedFileNotFound(ProtectedFileError):
    """A ticket is malformed, unauthenticated, or bound to another asset."""


class ProtectedFileGone(ProtectedFileError):
    """A valid signed ticket has expired."""


class ProtectedFileRangeError(ProtectedFileError):
    """A requested HTTP byte range is malformed or unsatisfiable."""


class ProtectedFileUnavailable(ProtectedFileError):
    """The configured immutable bytes are absent or fail integrity checks."""


@dataclass(frozen=True)
class FileAuthorization:
    """One bounded bearer URL for a verified purchased file."""

    url: str
    expires_at: datetime


@dataclass(frozen=True)
class FileTicket:
    """Authenticated immutable identity carried by a signed bearer."""

    merchant_id: str
    purchase_id: str
    asset_id: str
    artifact_sha256: str
    expires_at: datetime


@dataclass(frozen=True)
class ProtectedFileSlice:
    """Verified immutable file interval and response metadata."""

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


class ProtectedFileDelivery:
    """Sign and open guest downloads from a non-public content-addressed root."""

    def __init__(self, *, root: Path, token_key: bytes, download_base_url: str) -> None:
        if len(token_key) < 32:
            raise ValueError("protected-file token key must contain at least 32 bytes")
        resolved = root.resolve()
        if not root.is_absolute():
            raise ValueError("protected-file custody root must be absolute")
        parsed = urlparse(download_base_url)
        if (
            not download_base_url.endswith("/")
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or (
                parsed.scheme != "https"
                and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"})
            )
        ):
            raise ValueError("protected-file download base must be an absolute HTTPS directory")
        self._root = resolved
        self._key = token_key
        self._base_url = download_base_url

    def authorize(
        self,
        merchant_id: str,
        purchase_id: str,
        asset: PurchaseAsset,
        *,
        now: datetime,
    ) -> FileAuthorization:
        """Verify current custody and issue a two-hour signed bearer URL."""

        self._verified_path(asset)
        issued_at = self._utc(now)
        ticket = FileTicket(
            merchant_id=merchant_id,
            purchase_id=purchase_id,
            asset_id=asset.asset_id,
            artifact_sha256=asset.artifact_sha256,
            expires_at=issued_at + AUTHORIZATION_LIFETIME,
        )
        token = self._encode(ticket)
        return FileAuthorization(url=f"{self._base_url}{token}", expires_at=ticket.expires_at)

    def inspect(self, token: str, *, now: datetime) -> FileTicket:
        """Authenticate one ticket before any purchase or asset lookup."""

        try:
            payload_encoded, signature_encoded = token.split(".", 1)
            payload = self._decode(payload_encoded)
            signature = self._decode(signature_encoded)
        except (ValueError, UnicodeError) as exc:
            raise ProtectedFileNotFound("protected file ticket not found") from exc
        expected = hmac.new(self._key, b"purchase-file\0" + payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ProtectedFileNotFound("protected file ticket not found")
        try:
            value = json.loads(payload)
            if set(value) != {"v", "merchant", "purchase", "asset", "sha256", "expires"}:
                raise ValueError
            if type(value["v"]) is not int or value["v"] != _TOKEN_VERSION:
                raise ValueError
            if type(value["expires"]) is not int:
                raise ValueError
            for field in ("merchant", "purchase", "asset"):
                if not isinstance(value[field], str) or not value[field] or len(value[field]) > 128:
                    raise ValueError
            if (
                not isinstance(value["sha256"], str)
                or re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is None
            ):
                raise ValueError
            ticket = FileTicket(
                merchant_id=value["merchant"],
                purchase_id=value["purchase"],
                asset_id=value["asset"],
                artifact_sha256=value["sha256"],
                expires_at=datetime.fromtimestamp(value["expires"], tz=UTC),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ProtectedFileNotFound("protected file ticket not found") from exc
        if ticket.expires_at <= self._utc(now):
            raise ProtectedFileGone("protected file ticket has expired")
        return ticket

    def open(
        self,
        ticket: FileTicket,
        asset: PurchaseAsset,
        range_header: str | None,
    ) -> ProtectedFileSlice:
        """Re-verify the ticket binding and immutable bytes, then select a range."""

        if ticket.asset_id != asset.asset_id or not hmac.compare_digest(
            ticket.artifact_sha256, asset.artifact_sha256
        ):
            raise ProtectedFileNotFound("protected file ticket not found")
        path = self._verified_path(asset)
        start, end = self._range(range_header, asset.byte_length)
        return ProtectedFileSlice(
            path=path,
            start=start,
            end=end,
            total=asset.byte_length,
            media_type=asset.media_type,
            filename=f"{asset.asset_id}{self._extension(asset.media_type)}",
            artifact_sha256=asset.artifact_sha256,
        )

    @staticmethod
    def iter_bytes(item: ProtectedFileSlice) -> Iterator[bytes]:
        """Yield exactly the authenticated interval without buffering the asset."""

        remaining = item.length
        with item.path.open("rb") as handle:
            handle.seek(item.start)
            while remaining:
                chunk = handle.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ProtectedFileUnavailable(
                        "protected file ended before its catalogued length"
                    )
                remaining -= len(chunk)
                yield chunk

    def _verified_path(self, asset: PurchaseAsset) -> Path:
        path = (self._root / asset.artifact_sha256[:2] / asset.artifact_sha256).resolve()
        if not path.is_relative_to(self._root) or not path.is_file():
            raise ProtectedFileUnavailable("catalogued protected file is unavailable")
        if path.stat().st_size != asset.byte_length:
            raise ProtectedFileUnavailable("protected file length does not match the catalogue")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                digest.update(chunk)
        if not hmac.compare_digest(digest.hexdigest(), asset.artifact_sha256):
            raise ProtectedFileUnavailable("protected file digest does not match the catalogue")
        return path

    def _encode(self, ticket: FileTicket) -> str:
        payload = json.dumps(
            {
                "asset": ticket.asset_id,
                "expires": int(ticket.expires_at.timestamp()),
                "merchant": ticket.merchant_id,
                "purchase": ticket.purchase_id,
                "sha256": ticket.artifact_sha256,
                "v": _TOKEN_VERSION,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        signature = hmac.new(self._key, b"purchase-file\0" + payload, hashlib.sha256).digest()
        return f"{self._encode_bytes(payload)}.{self._encode_bytes(signature)}"

    @staticmethod
    def _encode_bytes(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    @staticmethod
    def _decode(value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    @staticmethod
    def _range(value: str | None, total: int) -> tuple[int, int]:
        if value is None:
            return 0, total - 1
        match = _RANGE_PATTERN.fullmatch(value.strip())
        if match is None or not any(match.groups()):
            raise ProtectedFileRangeError("invalid single byte range")
        start_raw, end_raw = match.groups()
        if not start_raw:
            length = int(end_raw)
            if length <= 0:
                raise ProtectedFileRangeError("invalid suffix byte range")
            return max(0, total - length), total - 1
        start = int(start_raw)
        if start >= total:
            raise ProtectedFileRangeError("byte range starts beyond the asset")
        end = total - 1 if not end_raw else min(int(end_raw), total - 1)
        if end < start:
            raise ProtectedFileRangeError("byte range end precedes start")
        return start, end

    @staticmethod
    def _extension(media_type: str) -> str:
        return {
            "audio/flac": ".flac",
            "audio/mpeg": ".mp3",
            "audio/wav": ".wav",
        }.get(media_type, ".bin")

    @staticmethod
    def _utc(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
