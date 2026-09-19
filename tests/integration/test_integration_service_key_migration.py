# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration identity schema migration tests
"""Alembic proof that an existing database gains hash-only key custody."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_existing_database_adds_service_identity_without_key_loss(tmp_path: Path) -> None:
    """Upgrade from the preceding head and refuse a destructive downgrade."""
    repository = Path(__file__).resolve().parents[2]
    database = tmp_path / "integration-migration.sqlite"
    url = f"sqlite:///{database}"
    config = Config(str(repository / "alembic.ini"))
    config.set_main_option("script_location", str(repository / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", url)

    command.upgrade(config, "c0d1e2f3a4b5")
    engine = create_engine(url)
    assert "integration_service_keys" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(url)
    inspector = inspect(engine)
    assert "integration_service_keys" in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("integration_service_keys")}
    assert {"key_id", "tenant_id", "secret_sha256", "scopes_json", "revoked_at"} <= columns
    assert "service_key" not in columns
    assert "ix_integration_service_keys_tenant_id" in {
        index["name"] for index in inspector.get_indexes("integration_service_keys")
    }
    engine.dispose()

    with pytest.raises(RuntimeError, match="downgrade is disabled"):
        command.downgrade(config, "c0d1e2f3a4b5")
    engine = create_engine(url)
    assert "integration_service_keys" in inspect(engine).get_table_names()
    engine.dispose()
