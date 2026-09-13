# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Verified retained-result stream
"""Deliver prevalidated encrypted result custody in bounded plaintext chunks."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, BinaryIO

from fluctara.db.field_seal import PHISealCorruption

if TYPE_CHECKING:
    from fluctara.billing.resource_results import ResultReceipt

ChunkDecoder = Callable[[str, int, tuple[object, object]], bytes]


class VerifiedResultStream(Iterator[bytes]):
    """Iterate a result from verified encrypted anonymous-file custody.

    Validation copies only existing encrypted chunk envelopes into an unlinked
    temporary file. Response iteration decrypts one envelope at a time, creates no
    plaintext file and holds no database transaction. Call :meth:`close` if the
    consumer stops before exhaustion.
    """

    def __init__(
        self,
        receipt: ResultReceipt,
        storage: BinaryIO,
        identity: str,
        decode_chunk: ChunkDecoder,
    ) -> None:
        """Own one rewound encrypted spool after complete content validation."""
        self.receipt = receipt
        self._storage: BinaryIO | None = storage
        self._position = 0
        self._identity = identity
        self._decode_chunk = decode_chunk

    def __iter__(self) -> VerifiedResultStream:
        """Return this single-owner iterator."""
        return self

    def __next__(self) -> bytes:
        """Decrypt one bounded chunk from the already verified encrypted spool."""
        storage = self._storage
        if storage is None:
            raise StopIteration
        length_bytes = storage.read(8)
        if not length_bytes:
            if self._position != self.receipt.chunks:
                self.close()
                raise PHISealCorruption("Resource result changed after verification")
            self.close()
            raise StopIteration
        try:
            if len(length_bytes) != 8:
                raise ValueError("Invalid encrypted chunk length")
            length = int.from_bytes(length_bytes, "big")
            encrypted = storage.read(length)
            if length < 1 or len(encrypted) != length:
                raise ValueError("Incomplete encrypted chunk")
            row = (self._position, encrypted.decode("utf-8"))
            decoded = self._decode_chunk(self._identity, self._position, row)
        except (UnicodeError, ValueError, PHISealCorruption) as exc:
            self.close()
            raise PHISealCorruption("Verified resource stream is unavailable") from exc
        self._position += 1
        return decoded

    def close(self) -> None:
        """Release the encrypted spool after completion or client cancellation."""
        storage, self._storage = self._storage, None
        if storage is not None:
            storage.close()
