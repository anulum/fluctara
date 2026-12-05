# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared webhook replay store tests
"""Two connections to the rate-limiter database see one webhook claim."""

from __future__ import annotations

from pathlib import Path

from fluctara.webhooks.replay_store import SqliteReplayStore, signatures_match


def test_two_connections_share_one_claim(tmp_path: Path) -> None:
    path = tmp_path / "counters.sqlite"
    first = SqliteReplayStore(path)
    second = SqliteReplayStore(path)
    try:
        assert first.claim("terra", "t.digest", expires_at=500.0, now=100.0) == "acquired"
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0) == "in_flight"
        first.finish("terra", "t.digest")
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0) == "processed"
        assert second.claim("polar", "msg-1", expires_at=500.0, now=200.0) == "acquired"
        second.release("polar", "msg-1")
        assert first.claim("polar", "msg-1", expires_at=500.0, now=200.0) == "acquired"
        first.forget("terra")
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0) == "acquired"
    finally:
        first.close()
        second.close()


def test_a_non_ascii_signature_does_not_match() -> None:
    assert signatures_match("é" * 64, "ab" * 32) is False
    assert signatures_match("ab" * 32, "ab" * 32) is True
