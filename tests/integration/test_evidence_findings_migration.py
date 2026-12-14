# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Migration Tests
"""Exact schema and fail-closed downgrade proof for the finding ledger."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, bindparam, create_engine, inspect, text

from fluctara.db.engine import sqlite_url_for_path
from tests.migration_support import REVERSIBLE_HEAD


def _config(database_url: str) -> Config:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = database_url
    return config


def test_exact_schema_empty_downgrade_and_reupgrade(tmp_path: Path) -> None:
    """The two tables and five indexes survive a reversible empty round trip."""
    database_url = sqlite_url_for_path(tmp_path / "findings.db")
    config = _config(database_url)
    command.upgrade(config, "e7f8a9b0c1d2")
    engine = create_engine(database_url)
    assert "evidence_finding_heads" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(database_url)
    inspector = inspect(engine)
    assert [column["name"] for column in inspector.get_columns("evidence_finding_heads")] == [
        "row_id",
        "owner_id",
        "finding_id",
        "idempotency_key",
        "request_digest",
        "subject_ref",
        "current_revision",
        "current_digest",
        "current_revision_mac",
        "head_mac",
        "integrity_key_id",
        "created_at",
        "updated_at",
    ]
    assert {index["name"] for index in inspector.get_indexes("evidence_finding_heads")} == {
        "ix_evidence_finding_owner_updated",
        "uq_evidence_finding_owner_id",
        "uq_evidence_finding_owner_idempotency",
    }
    assert [column["name"] for column in inspector.get_columns("evidence_finding_revisions")] == [
        "row_id",
        "owner_id",
        "finding_id",
        "revision",
        "revision_json",
        "revision_digest",
        "previous_digest",
        "previous_mac",
        "revision_mac",
        "integrity_key_id",
        "recorded_at",
    ]
    assert {index["name"] for index in inspector.get_indexes("evidence_finding_revisions")} == {
        "ix_evidence_finding_history",
        "uq_evidence_finding_revision",
    }
    engine.dispose()

    command.downgrade(config, "e7f8a9b0c1d2")
    engine = create_engine(database_url)
    assert "evidence_finding_heads" not in inspect(engine).get_table_names()
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(database_url)
    assert "evidence_finding_revisions" in inspect(engine).get_table_names()
    engine.dispose()


def test_populated_downgrade_refuses_data_loss(tmp_path: Path) -> None:
    """A populated head or revision prevents destructive migration rollback."""
    database_url = sqlite_url_for_path(tmp_path / "populated.db")
    config = _config(database_url)
    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(database_url)
    now = datetime(2026, 8, 27, 18, tzinfo=UTC)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO evidence_finding_heads ("
                "owner_id, finding_id, idempotency_key, request_digest, subject_ref, "
                "current_revision, current_digest, current_revision_mac, head_mac, "
                "integrity_key_id, created_at, updated_at"
                ") VALUES ("
                ":owner, :finding, :request, :digest, :subject, 1, :digest, :mac, :mac, "
                ":key_id, :now, :now)"
            ).bindparams(bindparam("now", type_=DateTime(timezone=True))),
            {
                "owner": "owner",
                "finding": "finding",
                "request": "request",
                "digest": f"sha256:{'a' * 64}",
                "subject": "subject:" + "1" * 32,
                "mac": "b" * 64,
                "key_id": "c" * 16,
                "now": now,
            },
        )
    with pytest.raises(RuntimeError, match="must be exported"):
        command.downgrade(config, "e7f8a9b0c1d2")
    assert "evidence_finding_heads" in inspect(engine).get_table_names()
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM evidence_finding_heads"))
    engine.dispose()
    command.downgrade(config, "e7f8a9b0c1d2")
