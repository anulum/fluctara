# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retained resource operation results
"""Retain encrypted result chunks and dispatch provenance in the billing database.

Publication is one SQLite transaction. A complete retained result can reconcile a
worker that committed output but lost its response before quota settlement.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from contextlib import ExitStack, nullcontext
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.billing.resource_result_stream import VerifiedResultStream
from fluctara.billing.resource_schema import initialise_resource_schema
from fluctara.db.field_seal import PHISealCorruption, PHISealError, seal, unseal

_CHUNK_BYTES = 262144


class ResourceResultConflict(ValueError):
    """A retained operation already owns a different result or worker credential."""


class ResourceStorageFull(RuntimeError):
    """The operator's retained encrypted-content budget cannot admit more bytes."""


class ResourceResultUnavailable(PHISealError):
    """Verified delivery cannot create or write its transient encrypted spool."""


class ResultReceipt(BaseModel):
    """Internal encrypted custody; worker is never part of a client response model."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal["fluctara.resource-result.v1"] = "fluctara.resource-result.v1"
    owner: str = Field(min_length=1, max_length=256)
    operation_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    worker: str = Field(pattern=r"^[0-9a-f]{32}$")
    media_type: str = Field(pattern=r"^[a-z0-9.+-]+/[a-z0-9.+-]+$", max_length=128)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)
    chunks: int = Field(ge=0)
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("headers")
    @classmethod
    def retained_headers(cls, values: dict[str, str]) -> dict[str, str]:
        """Retain only existing generator attachment and provenance headers."""
        allowed = {
            "content-disposition",
            "x-fluctara-environmental-receipt-sha256",
            "x-fluctara-soundscape-passport-sha256",
            "x-fluctara-soundscape-package-sha256",
        }
        normalised: dict[str, str] = {}
        for name, value in values.items():
            key = name.lower()
            if (
                key not in allowed
                or key in normalised
                or len(value) > 512
                or any(ord(character) < 32 or ord(character) > 126 for character in value)
            ):
                raise ValueError("Invalid retained resource response header")
            normalised[key] = value
        return normalised


def result_identity(owner: str, operation_id: str) -> str:
    """Keep raw account identity out of unsealed storage keys."""
    return hashlib.sha256(json.dumps([owner, operation_id]).encode()).hexdigest()


class ResourceResults:
    """Publish and read account-bound encrypted results without modifying purchased assets.

    Parameters
    ----------
    path : str
        Shared billing SQLite database. Encryption requires the existing PHI key.
    max_stored_bytes : int or None
        Positive shared ciphertext budget. None reads FLUCTARA_RESOURCE_STORAGE_BYTES,
        defaulting to one GiB. All database writers must use the same limit.
        Existing results are never removed or refused merely because it is lowered.
    """

    def __init__(self, path: str, *, max_stored_bytes: int | None = None) -> None:
        """Open result custody alongside other billing tables."""
        if max_stored_bytes is None:
            max_stored_bytes = int(os.environ.get("FLUCTARA_RESOURCE_STORAGE_BYTES", str(2**30)))
        if type(max_stored_bytes) is not int or max_stored_bytes < 1:
            raise ValueError("Resource storage budget must be a positive integer")
        self._max_stored_bytes = max_stored_bytes
        self._path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        try:
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("BEGIN IMMEDIATE")
            initialise_resource_schema(self._db, "resource-results")
            self._db.commit()
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        """Close the result connection after owned publications have completed."""
        with self._lock:
            self._db.close()

    def ensure_capacity(self, minimum_bytes: int = 0) -> None:
        """Refuse new computation when retained encrypted content fills the budget.

        This is an advisory pre-dispatch check, not a byte reservation. Publication
        checks actual encrypted lengths again inside its write transaction.
        minimum_bytes is a conservative lower bound on uncompressed output, not
        a memory estimate or encrypted byte reservation. The budget excludes
        SQLite indexes, journals and unrelated billing tables.
        """
        if type(minimum_bytes) is not int or minimum_bytes < 0:
            raise ValueError("Minimum output size must be a nonnegative integer")
        with self._lock:
            stored = self._stored_bytes()
            if stored >= self._max_stored_bytes or minimum_bytes > self._max_stored_bytes - stored:
                raise ResourceStorageFull("Audio result storage capacity is exhausted")

    def _stored_bytes(self) -> int:
        """Read retained ciphertext lengths in the caller's transaction or snapshot."""
        row = self._db.execute(
            "SELECT (SELECT COALESCE(SUM(length(CAST(receipt AS BLOB))),0) "
            "FROM resource_results) + "
            "(SELECT COALESCE(SUM(length(CAST(payload AS BLOB))),0) "
            "FROM resource_result_chunks)"
        ).fetchone()
        return int(row[0])

    def publish(
        self,
        owner: str,
        operation_id: str,
        worker: str,
        data: bytes,
        media_type: str,
        *,
        headers: dict[str, str] | None = None,
        require_admission: bool = True,
    ) -> ResultReceipt:
        """Atomically publish encrypted bytes, or replay identical existing custody.

        Parameters
        ----------
        owner : str
            Authenticated account, supplied by the dispatch owner.
        operation_id : str
            Server-generated ledger operation identifier.
        worker : str
            Private token returned by the ledger's successful dispatch claim.
        data : bytes
            Completed result from the actual renderer or exporter.
        media_type : str
            Validated response media type without untrusted header parameters.
        headers : dict of str to str or None
            Existing attachment and provenance headers to replay with the bytes.
        require_admission : bool
            Require a matching running ledger worker in the publication transaction.
            False is only for standalone custody stores with no operation dispatcher.

        Returns
        -------
        ResultReceipt
            Immutable result provenance, including its actual content digest.

        Raises
        ------
        ResourceResultConflict
            The operation already owns different result custody.
        PHISealError
            Existing encryption configuration cannot protect the result.
        """
        receipt = ResultReceipt(
            owner=owner,
            operation_id=operation_id,
            worker=worker,
            media_type=media_type,
            sha256=hashlib.sha256(data).hexdigest(),
            size=len(data),
            chunks=(len(data) + _CHUNK_BYTES - 1) // _CHUNK_BYTES,
            headers=headers or {},
        )
        encrypted_receipt = seal(receipt.model_dump_json())
        identity = result_identity(owner, operation_id)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                previous = self._db.execute(
                    "SELECT receipt FROM resource_results WHERE identity=?",
                    (identity,),
                ).fetchone()
                if previous is not None:
                    existing = self.receipt(owner, operation_id)
                    if existing != receipt:
                        raise ResourceResultConflict("Operation result cannot be replaced")
                    self._db.commit()
                    return existing
                if (
                    require_admission
                    or self._db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='resource_operations'"
                    ).fetchone()
                ):
                    admitted = self._db.execute(
                        "SELECT status,worker FROM resource_operations "
                        "WHERE owner=? AND operation_id=?",
                        (owner, operation_id),
                    ).fetchone()
                    if admitted != ("started", worker):
                        raise ResourceResultConflict(
                            "Result publisher no longer owns admitted work"
                        )
                stored_bytes = self._stored_bytes() + len(encrypted_receipt.encode())
                if stored_bytes > self._max_stored_bytes:
                    raise ResourceStorageFull("Audio result storage capacity is exhausted")
                self._db.execute(
                    "INSERT INTO resource_results VALUES (?,?)", (identity, encrypted_receipt)
                )
                for position, offset in enumerate(range(0, len(data), _CHUNK_BYTES)):
                    payload = json.dumps(
                        {
                            "identity": identity,
                            "position": position,
                            "data": base64.b64encode(data[offset : offset + _CHUNK_BYTES]).decode(
                                "ascii"
                            ),
                        }
                    )
                    encrypted_payload = seal(payload)
                    stored_bytes += len(encrypted_payload.encode())
                    if stored_bytes > self._max_stored_bytes:
                        raise ResourceStorageFull("Audio result storage capacity is exhausted")
                    self._db.execute(
                        "INSERT INTO resource_result_chunks VALUES (?,?,?)",
                        (identity, position, encrypted_payload),
                    )
                self._db.commit()
                return receipt
            except BaseException:
                self._db.rollback()
                raise

    def receipt(self, owner: str, operation_id: str) -> ResultReceipt:
        """Read internal custody; missing/foreign identity raises KeyError.

        A plaintext downgrade or mismatched encrypted identity raises
        PHISealCorruption. The returned worker token is for reconciliation only.
        """
        with self._lock:
            return self._read_receipt(self._db, owner, operation_id)

    @staticmethod
    def _read_receipt(
        connection: sqlite3.Connection, owner: str, operation_id: str
    ) -> ResultReceipt:
        """Validate one encrypted receipt on the supplied connection snapshot."""
        row = connection.execute(
            "SELECT receipt FROM resource_results WHERE identity=?",
            (result_identity(owner, operation_id),),
        ).fetchone()
        if row is None:
            raise KeyError("Resource result not found")
        if not isinstance(row[0], str) or not row[0].startswith("phi1:"):
            raise PHISealCorruption("Resource result is not encrypted")
        try:
            value = ResultReceipt.model_validate_json(unseal(row[0]))
        except ValueError as exc:
            raise PHISealCorruption("Resource result receipt is malformed") from exc
        if (
            value.owner != owner
            or value.operation_id != operation_id
            or value.schema_version != "fluctara.resource-result.v1"
        ):
            raise PHISealCorruption("Resource result identity or version mismatch")
        return value

    @staticmethod
    def _decode_chunk(identity: str, expected_position: int, row: tuple[object, object]) -> bytes:
        """Validate and decrypt one ``(position, payload)`` chunk row without adjacent chunks."""
        position, encrypted = row
        if (
            type(position) is not int
            or position != expected_position
            or not isinstance(encrypted, str)
            or not encrypted.startswith("phi1:")
        ):
            raise PHISealCorruption("Resource result chunk sequence is invalid")
        try:
            payload = json.loads(unseal(encrypted))
            if (
                not isinstance(payload, dict)
                or set(payload) != {"identity", "position", "data"}
                or type(payload["position"]) is not int
                or not isinstance(payload["data"], str)
            ):
                raise ValueError("Invalid chunk fields")
            decoded = base64.b64decode(payload["data"], validate=True)
        except (ValueError, TypeError) as exc:
            raise PHISealCorruption("Resource result chunk is malformed") from exc
        if payload["identity"] != identity or payload["position"] != position:
            raise PHISealCorruption("Resource result chunk belongs to different custody")
        return decoded

    @classmethod
    def _verify_content(
        cls,
        connection: sqlite3.Connection,
        identity: str,
        receipt: ResultReceipt,
        storage: BinaryIO,
    ) -> None:
        """Validate every chunk and copy its length-prefixed encrypted envelope to the spool."""
        digest = hashlib.sha256()
        size = 0
        count = 0
        cursor = connection.execute(
            "SELECT position,payload FROM resource_result_chunks "
            "WHERE identity=? ORDER BY position",
            (identity,),
        )
        for row in cursor:
            decoded = cls._decode_chunk(identity, count, row)
            encoded = cast(str, row[1]).encode("utf-8")
            if storage.write(len(encoded).to_bytes(8, "big")) != 8:
                raise OSError("Incomplete encrypted result spool write")
            if storage.write(encoded) != len(encoded):
                raise OSError("Incomplete encrypted result spool write")
            digest.update(decoded)
            size += len(decoded)
            count += 1
        if count != receipt.chunks or size != receipt.size or digest.hexdigest() != receipt.sha256:
            raise PHISealCorruption("Resource result content is incomplete or changed")

    def read(self, owner: str, operation_id: str) -> tuple[ResultReceipt, bytes]:
        """Verify all retained chunks before returning bytes for authenticated delivery.

        No partial response is returned when storage is corrupt or incomplete.
        Hash verification is incremental, but delivery still materialises one
        complete result to match the current renderer response API.
        """
        with self._lock:
            receipt = self.receipt(owner, operation_id)
            identity = result_identity(owner, operation_id)
            result = BytesIO()
            digest = hashlib.sha256()
            count = 0
            cursor = self._db.execute(
                "SELECT position,payload FROM resource_result_chunks "
                "WHERE identity=? ORDER BY position",
                (identity,),
            )
            for row in cursor:
                decoded = self._decode_chunk(identity, count, row)
                result.write(decoded)
                digest.update(decoded)
                count += 1
            if (
                count != receipt.chunks
                or result.tell() != receipt.size
                or digest.hexdigest() != receipt.sha256
            ):
                raise PHISealCorruption("Resource result content is incomplete or changed")
            return receipt, result.getvalue()

    def open_verified(self, owner: str, operation_id: str) -> VerifiedResultStream:
        """Verify complete custody before returning a bounded plaintext iterator.

        File-backed stores use a dedicated read transaction during validation.
        Encrypted envelopes are copied to an unlinked temporary file, the transaction
        closes before this method returns, and iteration decrypts one validated
        envelope at a time. No plaintext file or response-sized byte buffer is
        created. The caller must close an abandoned iterator.
        """
        directory = None if self._path == ":memory:" else Path(self._path).parent
        with ExitStack() as cleanup:
            try:
                storage = cleanup.enter_context(tempfile.TemporaryFile(mode="w+b", dir=directory))
            except OSError as exc:
                raise ResourceResultUnavailable("Encrypted result spool is unavailable") from exc
            connection = (
                self._db
                if self._path == ":memory:"
                else sqlite3.connect(self._path, timeout=15, check_same_thread=False)
            )
            owns_connection = connection is not self._db
            try:
                if owns_connection:
                    connection.execute("PRAGMA query_only=ON")
                    connection.execute("BEGIN")
                with self._lock if not owns_connection else nullcontext():
                    receipt = self._read_receipt(connection, owner, operation_id)
                    identity = result_identity(owner, operation_id)
                    self._verify_content(connection, identity, receipt, storage)
                storage.seek(0)
            except OSError as exc:
                raise ResourceResultUnavailable("Encrypted result spool is unavailable") from exc
            finally:
                if owns_connection:
                    connection.close()
            stream = VerifiedResultStream(receipt, storage, identity, self._decode_chunk)
            # The verified stream now owns the spool; closing the stream releases the file.
            cleanup.pop_all()
        return stream
