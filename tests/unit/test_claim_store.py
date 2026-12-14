# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Store Tests
"""Real SQLite proof for claim custody, review, correction and revocation."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.claims.contracts import (
    ClaimCorrection,
    ClaimPromotion,
    ClaimRevocation,
    ClaimSubmission,
)
from fluctara.claims.policy import ClaimPolicyViolation
from fluctara.claims.store import (
    ClaimIdempotencyConflict,
    ClaimIntegrityError,
    ClaimLifecycleStore,
    ClaimRevisionConflict,
    derive_claim_integrity_key,
)

NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
DIGEST = f"sha256:{'a' * 64}"
KEY = b"claim-test-integrity-key-material" * 2


def _submission(**changes: object) -> ClaimSubmission:
    body: dict[str, object] = {
        "idempotency_key": "submission-1",
        "statement": "A bounded non-clinical product statement.",
        "origin": "evidence_review",
        "intended_use": "product_claim",
        "stage": "speculative",
        "source": {"source_id": "source-1", "source_version": "1", "source_sha256": DIGEST},
        "evidence": ({"graph_id": "graph-1", "graph_revision": 1, "graph_sha256": DIGEST},),
        "expires_at": NOW + timedelta(days=30),
    }
    body.update(changes)
    return ClaimSubmission.model_validate(body)


def _store(path: str | Path = ":memory:") -> ClaimLifecycleStore:
    return ClaimLifecycleStore(path, integrity_key=KEY, clock=lambda: NOW)


def _promotion(revision: int, stage: str, **changes: object) -> ClaimPromotion:
    body: dict[str, object] = {
        "expected_revision": revision,
        "target_stage": stage,
        "evidence": (
            {
                "graph_id": f"graph-{revision + 1}",
                "graph_revision": 1,
                "graph_sha256": DIGEST,
            },
        ),
        "reason": f"Reviewed {stage}",
        "expires_at": NOW + timedelta(days=30),
        "reviewer_kind": "accountable_human",
    }
    body.update(changes)
    return ClaimPromotion.model_validate(body)


def _correction(**changes: object) -> ClaimCorrection:
    body: dict[str, object] = {
        "expected_revision": 1,
        "statement": "Corrected evidence statement.",
        "intended_use": "evidence_statement",
        "evidence": ({"graph_id": "graph-2", "graph_revision": 1, "graph_sha256": DIGEST},),
        "reason": "Source correction",
        "expires_at": NOW + timedelta(days=20),
    }
    body.update(changes)
    return ClaimCorrection.model_validate(body)


def _to_product_supported(store: ClaimLifecycleStore) -> object:
    current = store.submit_claim("owner", _submission())
    for target in ("exploratory", "measured", "analysed", "replicated", "product_supported"):
        current = store.promote_claim(
            "reviewer",
            current.claim_id,
            _promotion(current.revision, target),
            evidence_clear=True,
        )
    return current


def test_real_store_covers_owner_history_review_and_build_authority(tmp_path: Path) -> None:
    """One file-backed lifecycle crosses every successful public store surface."""

    path = tmp_path / "claims.db"
    store = _store(path)
    initial = store.submit_claim("owner", _submission())
    replay = store.submit_claim("owner", _submission())
    assert replay == initial
    assert store.get_claim("owner", initial.claim_id) == initial
    assert store.get_claim("other", initial.claim_id) is None
    assert store.get_for_review(initial.claim_id) == initial
    assert store.get_for_review("missing") is None
    assert store.list_claims("owner") == (initial,)
    assert store.list_claims("other") == ()
    assert store.list_for_review() == (initial,)
    assert store.list_history("other", initial.claim_id) is None

    current = initial
    for target in ("exploratory", "measured", "analysed", "replicated", "product_supported"):
        current = store.promote_claim(
            "reviewer",
            current.claim_id,
            _promotion(current.revision, target),
            evidence_clear=True,
        )
    assert [item.revision for item in store.list_history("owner", initial.claim_id) or ()] == list(
        range(1, 7)
    )
    assert (
        store.authorise_build(
            current.claim_id,
            current.revision,
            current.record_sha256,
            current.integrity_mac,
            now=NOW,
        )
        == current
    )
    store.close()

    reopened = _store(path)
    assert reopened.get_claim("owner", initial.claim_id) == current
    reopened.close()


def test_correction_and_revocation_preserve_history_and_fail_closed() -> None:
    """Correction demotes, revocation terminates, and stale writers cannot mutate."""

    store = _store()
    initial = store.submit_claim("owner", _submission())
    correction = _correction()
    assert store.correct_claim("other", initial.claim_id, correction) is None
    corrected = store.correct_claim("owner", initial.claim_id, correction)
    assert corrected is not None
    assert corrected.stage == "speculative"
    with pytest.raises(ClaimRevisionConflict, match="not current"):
        store.correct_claim("owner", initial.claim_id, correction)
    revocation = ClaimRevocation(expected_revision=2, reason="Evidence withdrawn")
    assert store.revoke_claim("other", initial.claim_id, revocation) is None
    revoked = store.revoke_claim("owner", initial.claim_id, revocation)
    assert revoked is not None and revoked.disposition == "revoked"
    with pytest.raises(ClaimPolicyViolation, match="already revoked"):
        store.revoke_claim(
            "owner",
            initial.claim_id,
            ClaimRevocation(expected_revision=3, reason="again"),
        )
    with pytest.raises(ClaimPolicyViolation, match="cannot be corrected"):
        store.correct_claim(
            "owner",
            initial.claim_id,
            ClaimCorrection.model_validate(
                {
                    "expected_revision": 3,
                    "statement": "No resurrection.",
                    "intended_use": "evidence_statement",
                    "evidence": (
                        {
                            "graph_id": "graph-3",
                            "graph_revision": 1,
                            "graph_sha256": DIGEST,
                        },
                    ),
                    "reason": "attempt",
                    "expires_at": NOW + timedelta(days=1),
                }
            ),
        )


def test_store_rejects_conflicts_invalid_time_and_bad_receipts() -> None:
    """Idempotency, revision, expiry, automation and build receipts are exact."""

    store = _store()
    with pytest.raises(ClaimPolicyViolation, match="future"):
        store.submit_claim("owner", _submission(expires_at=NOW))
    initial = store.submit_claim("owner", _submission())
    with pytest.raises(ClaimIdempotencyConflict, match="conflicts"):
        store.submit_claim("owner", _submission(statement="Changed"))
    with pytest.raises(ClaimRevisionConflict, match="unavailable"):
        store.promote_claim(
            "reviewer",
            "missing",
            _promotion(1, "exploratory"),
            evidence_clear=True,
        )
    with pytest.raises(ClaimRevisionConflict, match="not current"):
        store.promote_claim(
            "reviewer",
            initial.claim_id,
            _promotion(2, "exploratory"),
            evidence_clear=True,
        )
    with pytest.raises(ClaimPolicyViolation, match="accountable human"):
        store.promote_claim(
            "reviewer",
            initial.claim_id,
            _promotion(1, "exploratory", reviewer_kind="automated_system"),
            evidence_clear=True,
        )
    with pytest.raises(ClaimPolicyViolation, match="future"):
        store.correct_claim(
            "owner",
            initial.claim_id,
            ClaimCorrection.model_validate(
                {
                    "expected_revision": 1,
                    "statement": "Correction",
                    "intended_use": "product_claim",
                    "evidence": (
                        {
                            "graph_id": "graph-2",
                            "graph_revision": 1,
                            "graph_sha256": DIGEST,
                        },
                    ),
                    "reason": "expired",
                    "expires_at": NOW,
                }
            ),
        )
    with pytest.raises(ClaimRevisionConflict, match="not current"):
        store.revoke_claim(
            "owner",
            initial.claim_id,
            ClaimRevocation(expected_revision=2, reason="stale"),
        )
    with pytest.raises(ClaimPolicyViolation, match="fresh evidence"):
        store.promote_claim(
            "reviewer",
            initial.claim_id,
            ClaimPromotion.model_validate(
                {
                    "expected_revision": 1,
                    "target_stage": "exploratory",
                    "evidence": initial.evidence,
                    "reason": "same evidence",
                    "expires_at": NOW + timedelta(days=1),
                    "reviewer_kind": "accountable_human",
                }
            ),
            evidence_clear=True,
        )
    with pytest.raises(ClaimPolicyViolation, match="replacement evidence"):
        store.correct_claim(
            "owner",
            initial.claim_id,
            ClaimCorrection.model_validate(
                {
                    "expected_revision": 1,
                    "statement": "Correction",
                    "intended_use": "product_claim",
                    "evidence": initial.evidence,
                    "reason": "same evidence",
                    "expires_at": NOW + timedelta(days=1),
                }
            ),
        )
    for revision, digest, mac in (
        (2, initial.record_sha256, initial.integrity_mac),
        (1, f"sha256:{'f' * 64}", initial.integrity_mac),
        (1, initial.record_sha256, "f" * 64),
    ):
        with pytest.raises(ClaimPolicyViolation, match="stale or invalid"):
            store.authorise_build(initial.claim_id, revision, digest, mac, now=NOW)
    with pytest.raises(ClaimPolicyViolation, match="unavailable"):
        store.authorise_build("missing", 1, DIGEST, "f" * 64, now=NOW)


@pytest.mark.parametrize(
    "column",
    ["record_json", "record_digest", "previous_record_mac", "record_mac"],
)
def test_revision_tamper_is_detected(tmp_path: Path, column: str) -> None:
    """Every stored revision authenticity component participates in replay."""

    path = tmp_path / f"{column}.db"
    store = _store(path)
    claim = store.submit_claim("owner", _submission())
    store.close()
    value = "{}" if column == "record_json" else "tampered"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            f"UPDATE claim_lifecycle_revisions SET {column}=? WHERE claim_id=?",  # nosec B608
            (value, claim.claim_id),
        )
    reopened = _store(path)
    with pytest.raises((ClaimIntegrityError, ValueError)):
        reopened.get_claim("owner", claim.claim_id)


@pytest.mark.parametrize(
    "column",
    ["latest_revision", "head_digest", "head_record_mac", "head_mac"],
)
def test_head_tamper_is_detected(tmp_path: Path, column: str) -> None:
    """Every current-head field is authenticated."""

    path = tmp_path / f"head-{column}.db"
    store = _store(path)
    claim = store.submit_claim("owner", _submission())
    store.close()
    value: object = 2 if column == "latest_revision" else "tampered"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            f"UPDATE claim_lifecycle_heads SET {column}=? WHERE claim_id=?",  # nosec B608
            (value, claim.claim_id),
        )
    reopened = _store(path)
    with pytest.raises(ClaimIntegrityError):
        reopened.get_claim("owner", claim.claim_id)


def test_integrity_key_and_clock_configuration_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Development derivation works while weak keys and naive clocks are rejected."""

    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    assert len(derive_claim_integrity_key()) == 32
    assert derive_claim_integrity_key("x" * 32) == derive_claim_integrity_key("x" * 32)
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        ClaimLifecycleStore(":memory:", integrity_key=b"short")
    store = ClaimLifecycleStore(
        ":memory:",
        integrity_key=KEY,
        clock=lambda: datetime(2026, 8, 26),
    )
    with pytest.raises(RuntimeError, match="aware timestamp"):
        store.submit_claim("owner", _submission())
    store.close()
    store.close()

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    with pytest.raises(RuntimeError, match="must be explicit"):
        derive_claim_integrity_key()
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        derive_claim_integrity_key("short")


def test_head_without_revisions_is_detected(tmp_path: Path) -> None:
    """A surviving head cannot authenticate an erased revision history."""

    path = tmp_path / "missing-history.db"
    store = _store(path)
    claim = store.submit_claim("owner", _submission())
    store.close()
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "DELETE FROM claim_lifecycle_revisions WHERE claim_id=?",
            (claim.claim_id,),
        )
    reopened = _store(path)
    with pytest.raises(ClaimIntegrityError, match="has no revisions"):
        reopened.get_claim("owner", claim.claim_id)
