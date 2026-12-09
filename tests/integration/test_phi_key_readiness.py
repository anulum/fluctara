# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secret-free PHI key readiness integration
"""Run the read-only operator probe against real temporary SQLite databases."""

from __future__ import annotations

import os
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session
from tools.check_phi_key_readiness import main

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import seal
from fluctara.db.models import GenericStore


def _database(path: Path, payload: str | None) -> None:
    """Create the production GenericStore schema with one sealed row or none."""
    engine = create_engine(sqlite_url_for_path(path))
    cast(Table, GenericStore.__table__).create(engine)
    with Session(engine) as session:
        if payload is not None:
            session.add(
                GenericStore(
                    engine="health_data",
                    entity_type="observation",
                    entity_id="sample",
                    user_id="owner",
                    data_json=payload,
                )
            )
            session.commit()
    engine.dispose()


def test_existing_sealed_row_decrypts_without_emitting_sensitive_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The positive result is read-only and prints no key, URL or row content."""
    key = "phi-probe-test-key"
    patient = "private-patient-record"
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", key)
    sealed = seal(patient)
    path = tmp_path / "phi.db"
    _database(path, sealed)
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(path))
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    before = path.read_bytes()

    assert main() == 0

    output = capsys.readouterr().out
    assert "READY_HERE" in output
    assert all(secret not in output for secret in (key, patient, sealed, str(path)))
    assert path.read_bytes() == before


def test_missing_key_fails_before_database_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing key cannot create an absent SQLite database or report readiness."""
    path = tmp_path / "absent.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(path))
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)

    assert main() == 1
    assert "NOT_READY" in capsys.readouterr().out
    assert not path.exists()


def test_wrong_key_reports_only_fixed_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Decrypt failure cannot leak the key, ciphertext or plaintext."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "first-key")
    sealed = seal("private-record")
    path = tmp_path / "phi.db"
    _database(path, sealed)
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(path))
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "wrong-key")

    assert main() == 1

    output = capsys.readouterr().out
    assert "NOT_READY" in output
    assert all(
        secret not in output for secret in ("wrong-key", "private-record", sealed, str(path))
    )


def test_no_sealed_row_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Presence alone is not reported as successful decryptability."""
    path = tmp_path / "phi.db"
    _database(path, None)
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(path))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-key")
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")

    assert main() == 2
    assert "UNVERIFIED" in capsys.readouterr().out


def test_without_production_context_is_unverified(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A developer shell cannot be mistaken for production readiness."""
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-key")

    assert main() == 2
    assert "UNVERIFIED" in capsys.readouterr().out


def test_invalid_database_url_cannot_leak_its_contents(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A malformed explicit URL yields only a fixed failure, never parser details."""
    marker = "private-db-password"
    monkeypatch.setenv("FLUCTARA_DB_URL", f"{marker} is not a database URL")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-key")
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")

    assert main() == 1
    output = capsys.readouterr().out
    assert "NOT_READY" in output
    assert marker not in output


def test_unqualified_postgresql_probe_cannot_report_ready(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A database dialect without real-surface proof remains explicitly unverified."""
    monkeypatch.setenv("FLUCTARA_DB_URL", "postgresql://user:dummy@localhost/phi")
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-key")
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")

    assert main() == 2
    assert "UNVERIFIED" in capsys.readouterr().out


def test_the_path_variable_reaches_a_database_whose_path_carries_url_delimiters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``FLUCTARA_ORM_DB_PATH`` with ``?`` or ``#`` probes that database, not a truncated path.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Parent of a directory whose name carries URL delimiters (no ``?`` on Windows).
    monkeypatch : pytest.MonkeyPatch
        Fixture that sets the key and replaces the session URL with the path variable.
    capsys : pytest.CaptureFixture[str]
        Captures the probe's verdict.
    """
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "phi-probe-test-key")
    directory = tmp_path / ("phi %3F#" + ("?" if os.name != "nt" else ""))
    directory.mkdir()
    path = directory / "phi.db"
    _database(path, seal("private-patient-record"))
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(path))
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    before = path.read_bytes()

    assert main() == 0

    assert "READY_HERE" in capsys.readouterr().out
    assert path.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == [directory.name]
