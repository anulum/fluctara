# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hypothesis property qualification for privacy consent-proof invariants
"""Exercise consent-proof minimisation, UTC normalisation, idempotence and retention expiry."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone

from hypothesis import example, given, settings
from hypothesis import strategies as st

from fluctara.privacy.consent_proof import (
    CONSENT_PROOF_DDL,
    CONSENT_PROOF_YEARS,
    ConsentProof,
    as_code,
    as_time,
    datacollection_proof,
    delete_expired,
    insert_proofs,
    proofs_for,
    retained_until,
)

_SAFE_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_SHA_CODE = re.compile(r"^sha256:[0-9a-f]{32}$")
_SHORT_CODE = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,24}", fullmatch=True)
_FREE_TEXT = st.text(min_size=0, max_size=80)
_UTC_DT = st.datetimes(
    min_value=datetime(2020, 1, 1),
    max_value=datetime(2035, 12, 31, 23, 59, 59),
    timezones=st.just(UTC),
)


@settings(max_examples=128, derandomize=True)
@example(raw=None)
@example(raw="   ")
@example(raw="biometric.eeg.v1")
@example(raw="user@example.com with free text\nline2")
@given(raw=st.one_of(st.none(), _SHORT_CODE, _FREE_TEXT))
def test_as_code_eliminates_free_text_and_preserves_valid_codes(raw: str | None) -> None:
    """Minimised consent codes never retain free text, spaces or e-mail characters."""
    result = as_code(raw, missing="purpose.unknown")
    assert _SAFE_CODE.fullmatch(result) is not None
    assert as_code(raw, missing="purpose.unknown") == result

    stripped = "" if raw is None else raw.strip()
    if not stripped:
        assert result == "purpose.unknown"
    elif _SAFE_CODE.fullmatch(stripped):
        assert result == stripped
    else:
        assert _SHA_CODE.fullmatch(result) is not None


@settings(max_examples=96, derandomize=True)
@example(moment=datetime(2024, 2, 29, 12, 30, 0), offset_minutes=120, garbage="not-a-date")
@example(moment=datetime(2026, 12, 14, 0, 0, 0), offset_minutes=-300, garbage="")
@given(
    moment=st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2035, 12, 31)),
    offset_minutes=st.integers(min_value=-720, max_value=840),
    garbage=st.text(alphabet="ghijklmnopqrstuvwxyz !@#/", min_size=0, max_size=24),
)
def test_as_time_normalises_timezones_and_rejects_non_timestamps(
    moment: datetime, offset_minutes: int, garbage: str
) -> None:
    """Timestamps normalise losslessly to UTC ISO-8601 while non-dates map to None."""
    aware = moment.replace(tzinfo=timezone(timedelta(minutes=offset_minutes)))
    expected_utc = aware.astimezone(UTC).isoformat()

    assert as_time(aware) == expected_utc
    assert as_time(aware.isoformat()) == expected_utc
    assert as_time(moment) == moment.replace(tzinfo=UTC).isoformat()
    assert as_time(garbage) is None
    assert as_time(None) is None


@settings(max_examples=64, derandomize=True)
@example(
    subject_a="sub-alpha",
    subject_b="sub-beta",
    erased_at=datetime(2024, 2, 29, 12, 0, 0, tzinfo=UTC),
    purpose="research.biometrics",
    version="notice 2026-12 / free text",
    granted=True,
    decided_at=datetime(2024, 1, 15, 8, 0, 0, tzinfo=UTC),
)
@given(
    subject_a=_SHORT_CODE,
    subject_b=_SHORT_CODE,
    erased_at=_UTC_DT,
    purpose=_FREE_TEXT,
    version=_FREE_TEXT,
    granted=st.booleans(),
    decided_at=_UTC_DT,
)
def test_consent_proof_sqlite_idempotence_isolation_and_expiry(
    subject_a: str,
    subject_b: str,
    erased_at: datetime,
    purpose: str,
    version: str,
    granted: bool,
    decided_at: datetime,
) -> None:
    """Consent proofs stay idempotent, PII-minimised, subject-isolated and expiry-bounded."""
    peer_subject = f"{subject_b}-peer" if subject_b == subject_a else subject_b
    reduced = datacollection_proof(
        {
            "purpose": purpose,
            "version": version,
            "granted": granted,
            "granted_at": decided_at.isoformat(),
            "revoked_at": None,
            "ip_address": "203.0.113.42",
            "email": "private@example.invalid",
        }
    )
    assert "203.0.113.42" not in reduced.purpose_id
    assert "private@example.invalid" not in reduced.notice_version
    assert _SAFE_CODE.fullmatch(reduced.purpose_id) is not None
    assert _SAFE_CODE.fullmatch(reduced.notice_version) is not None

    until_iso = retained_until(erased_at)
    until_dt = datetime.fromisoformat(until_iso)
    assert until_dt.year == erased_at.year + CONSENT_PROOF_YEARS
    assert until_dt.tzinfo == UTC

    later_erasure = erased_at + timedelta(days=30)
    peer_proof = ConsentProof(
        component_id="CMP-MAIL",
        purpose_id="account.notices",
        notice_version="v1",
        granted=not granted,
        decided_at=decided_at.isoformat(),
    )

    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript(CONSENT_PROOF_DDL)
        first_count = insert_proofs(conn, subject_a, "job-1", erased_at, [reduced, reduced])
        second_count = insert_proofs(conn, subject_a, "job-2", erased_at, [reduced])
        peer_count = insert_proofs(conn, peer_subject, "job-3", later_erasure, [peer_proof])
        conn.commit()

        assert first_count == 1
        assert second_count == 0
        assert peer_count == 1

        rows_a = proofs_for(conn, subject_a)
        rows_b = proofs_for(conn, peer_subject)
        assert len(rows_a) == 1
        assert len(rows_b) == 1
        assert rows_a[0]["source_job_id"] == "job-1"
        assert rows_b[0]["source_job_id"] == "job-3"

        before_expiry = delete_expired(conn, until_dt - timedelta(seconds=1))
        assert before_expiry == 0
        at_expiry = delete_expired(conn, until_dt)
        assert at_expiry == 1
        assert proofs_for(conn, subject_a) == []
        assert len(proofs_for(conn, peer_subject)) == 1
