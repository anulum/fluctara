# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Asset Set Migration Tests
"""Reversible preservation proof for the singular-to-set purchase migration."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from fluctara.db.engine import sqlite_url_for_path
from tests.migration_support import REVERSIBLE_HEAD


def test_legacy_purchase_is_preserved_across_asset_set_round_trip(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[2]
    database_url = sqlite_url_for_path(tmp_path / "purchase-assets.db")
    config = Config(str(repository / "alembic.ini"))
    config.set_main_option("script_location", str(repository / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = database_url

    command.upgrade(config, "f8a9b0c1d2e3")
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO commerce_purchase_access ("
                "merchant_id, purchase_id, order_id, checkout_id, email_digest, "
                "email_ciphertext, claim_token_ciphertext, consent_json, consent_sha256, "
                "asset_id, asset_sha256, state, access_generation, access_token_digest, "
                "access_expires_at, session_generation, session_token_digest, "
                "session_expires_at, recovery_count, recovery_window_started_at, "
                "payer_verified_at, activated_at, created_at, updated_at"
                ") VALUES ("
                ":merchant, :purchase, :order_id, NULL, :digest, :ciphertext, :ciphertext, "
                "'{}', :digest, :asset, :digest, 'active', 0, NULL, NULL, 0, NULL, NULL, "
                "0, NULL, NULL, NULL, :now, :now)"
            ),
            {
                "merchant": "merchant",
                "purchase": "purchase",
                "order_id": "order",
                "asset": "asset-flac",
                "digest": "a" * 64,
                "ciphertext": "purchase1:sealed",
                "now": "2026-08-31 00:00:00+00:00",
            },
        )
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(database_url)
    inspector = inspect(engine)
    assert "commerce_purchase_assets" in inspector.get_table_names()
    assert {column["name"] for column in inspector.get_columns("commerce_purchase_access")} >= {
        "purchase_id",
        "state",
    }
    assert {column["name"] for column in inspector.get_columns("commerce_purchase_access")} & {
        "asset_id",
        "asset_sha256",
    } == set()
    with engine.connect() as connection:
        migrated = connection.execute(
            text(
                "SELECT merchant_id, purchase_id, asset_id, asset_sha256 "
                "FROM commerce_purchase_assets"
            )
        ).one()
    assert tuple(migrated) == ("merchant", "purchase", "asset-flac", "a" * 64)
    engine.dispose()

    command.downgrade(config, "f8a9b0c1d2e3")
    engine = create_engine(database_url)
    inspector = inspect(engine)
    assert "commerce_purchase_assets" not in inspector.get_table_names()
    with engine.connect() as connection:
        restored = connection.execute(
            text("SELECT asset_id, asset_sha256 FROM commerce_purchase_access")
        ).one()
    assert tuple(restored) == ("asset-flac", "a" * 64)
    engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    assert "commerce_purchase_assets" in inspect(engine).get_table_names()
    engine.dispose()
