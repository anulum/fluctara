# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Alembic

from __future__ import annotations

import contextlib
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.util.exc import CommandError
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError
from tools import check_alembic_drift

from fluctara.db.engine import sqlite_url_for_path
from tests.alembic_support import alembic_config
from tests.migration_support import REVERSIBLE_HEAD


def test_upgrade_creates_tables() -> None:
    """Alembic head creates the expected production tables."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "users" in tables
    assert "ent_sessions" in tables
    assert "biometric_records" in tables
    assert "notification_escalation_policies" in tables
    assert "notification_preferences" in tables
    assert "notification_rules" in tables
    assert "qualification_claims" in tables
    assert "qualification_audit_events" in tables
    assert "programmes" in tables
    assert "programme_versions" in tables
    assert "programme_version_states" in tables
    assert "programme_assets" in tables
    assert "programme_skus" in tables
    assert "programme_collections" in tables
    assert "programme_collection_revisions" in tables
    assert "programme_audit_events" in tables
    assert "programme_idempotency" in tables
    assert "outcome_registry_revisions" in tables
    assert "self_tracking_studies" in tables
    assert "self_tracking_periods" in tables
    assert "self_tracking_events" in tables
    assert "measure_qualification_revisions" in tables
    assert "user_statistics_snapshots" in tables
    assert "alembic_version" in tables


def test_downgrade_and_upgrade() -> None:
    """Alembic can return to base and re-apply head on a clean database."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, REVERSIBLE_HEAD)
    command.downgrade(cfg, "base")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables_after_down = inspector.get_table_names()
    engine.dispose()
    command.upgrade(cfg, "head")
    engine2 = create_engine(db_url)
    inspector2 = inspect(engine2)
    tables_after_up = inspector2.get_table_names()
    engine2.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "users" not in tables_after_down
    assert "users" in tables_after_up


def test_self_tracking_study_migration_is_reversible() -> None:
    """The Experiment Studio revision creates and removes only its three tables."""

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "d6e7f8a9b0c1")
    engine = create_engine(db_url)
    assert "self_tracking_studies" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(cfg, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "self_tracking_studies",
        "self_tracking_periods",
        "self_tracking_events",
    } <= tables
    assert "uq_self_tracking_owner_id" in {
        item["name"] for item in inspector.get_indexes("self_tracking_studies")
    }
    engine.dispose()

    command.downgrade(cfg, "d6e7f8a9b0c1")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "self_tracking_studies" not in tables
    assert "self_tracking_periods" not in tables
    assert "self_tracking_events" not in tables
    assert "outcome_registry_revisions" in tables


def test_generic_store_dedup_migration_keeps_newest_and_adds_unique_index() -> None:
    """The generic_store migration collapses duplicates (newest wins) + locks uniqueness."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    # Stop one revision before the unique index so duplicates can be seeded.
    command.upgrade(cfg, "e5f6a7b8c9d0")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        for marker in ("oldest", "middle", "newest"):
            conn.execute(
                text(
                    "INSERT INTO generic_store (engine, entity_type, entity_id, data_json) "
                    "VALUES ('eng', 'item', 'dup', :d)"
                ),
                {"d": f'{{"v": "{marker}"}}'},
            )
    engine.dispose()

    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT data_json FROM generic_store WHERE entity_id = 'dup'")
        ).fetchall()
        indexes = {r[1] for r in conn.execute(text("PRAGMA index_list('generic_store')"))}
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)

    assert len(rows) == 1
    assert "newest" in rows[0][0]
    assert "uq_gs_entity" in indexes


def test_questionnaire_session_fk_dropped_but_user_fk_kept() -> None:
    """The questionnaire migration drops the spurious session_id -> ent_sessions FK.

    session_id becomes a soft correlation reference (no FK), so a submit carrying
    an id that was never persisted as a session no longer raises IntegrityError.
    The user_id -> users FK is retained (ensure_orm_user makes it satisfiable).
    """
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)

    # One revision before the FK drop: both FKs are present.
    command.upgrade(cfg, "f6a7b8c9d0e1")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        before = {
            r[2] for r in conn.execute(text("PRAGMA foreign_key_list(questionnaire_responses)"))
        }
    engine.dispose()

    command.upgrade(cfg, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    with engine.begin() as conn:
        after = {
            r[2] for r in conn.execute(text("PRAGMA foreign_key_list(questionnaire_responses)"))
        }
        indexes = {r[1] for r in conn.execute(text("PRAGMA index_list(questionnaire_responses)"))}
    engine.dispose()

    command.downgrade(cfg, "f6a7b8c9d0e1")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        restored = {
            (row[2], row[3], row[4], row[6])
            for row in conn.execute(text("PRAGMA foreign_key_list(questionnaire_responses)"))
        }
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)

    assert before == {"ent_sessions", "users"}
    assert after == {"users"}  # ent_sessions FK gone, user_id FK retained
    assert "ix_qr_session" in indexes  # the session_id index survives the rebuild
    assert ("ent_sessions", "session_id", "id", "SET NULL") in restored


def test_qualification_registry_migration_is_reversible() -> None:
    """The qualification revision creates and cleanly removes only its two tables."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "a7b8c9d0e1f2")
    engine = create_engine(db_url)
    assert "qualification_claims" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(cfg, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert {
        "qualification_claims",
        "qualification_audit_events",
    } <= set(inspector.get_table_names())
    claim_indexes = {item["name"] for item in inspector.get_indexes("qualification_claims")}
    assert "uq_qualification_owner_id_version" in claim_indexes
    engine.dispose()

    command.downgrade(cfg, "a7b8c9d0e1f2")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "qualification_claims" not in tables
    assert "qualification_audit_events" not in tables
    assert "users" in tables


def test_programme_catalogue_migration_is_reversible() -> None:
    """The catalogue revision creates and cleanly removes its normalized tables."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "b8c9d0e1f2a3")
    engine = create_engine(db_url)
    assert "programmes" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(cfg, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {
        "programmes",
        "programme_versions",
        "programme_version_states",
        "programme_assets",
        "programme_skus",
        "programme_collections",
        "programme_collection_revisions",
        "programme_audit_events",
        "programme_idempotency",
    } <= tables
    assert "uq_programme_owner_id" in {item["name"] for item in inspector.get_indexes("programmes")}
    assert "uq_programme_idempotency_owner_key" in {
        item["name"] for item in inspector.get_indexes("programme_idempotency")
    }
    engine.dispose()

    command.downgrade(cfg, "b8c9d0e1f2a3")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "programmes" not in tables
    assert "programme_idempotency" not in tables
    assert "qualification_claims" in tables


def test_passwordless_purchase_access_migration_is_exact_and_reversible() -> None:
    """Purchase custody owns an access row plus its immutable normalized asset set."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as file:
        db_path = file.name
    db_url = sqlite_url_for_path(db_path)
    config = alembic_config(db_url)
    command.upgrade(config, "b1c2d3e4f5a6")
    engine = create_engine(db_url)
    assert "commerce_purchase_access" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert [column["name"] for column in inspector.get_columns("commerce_purchase_access")] == [
        "row_id",
        "merchant_id",
        "purchase_id",
        "order_id",
        "checkout_id",
        "email_digest",
        "email_ciphertext",
        "claim_token_ciphertext",
        "consent_json",
        "consent_sha256",
        "state",
        "access_generation",
        "access_token_digest",
        "access_expires_at",
        "session_generation",
        "session_token_digest",
        "session_expires_at",
        "recovery_count",
        "recovery_window_started_at",
        "payer_verified_at",
        "activated_at",
        "created_at",
        "updated_at",
        "payer_email_digest",
    ]
    assert {index["name"] for index in inspector.get_indexes("commerce_purchase_access")} == {
        "ix_commerce_purchase_access_email",
        "ix_commerce_purchase_access_payer_email",
        "uq_commerce_purchase_access_id",
        "uq_commerce_purchase_access_order",
        "uq_commerce_purchase_access_token",
        "uq_commerce_purchase_session_token",
    }
    assert [column["name"] for column in inspector.get_columns("commerce_purchase_assets")] == [
        "row_id",
        "merchant_id",
        "purchase_id",
        "asset_id",
        "asset_sha256",
        "created_at",
    ]
    assert {index["name"] for index in inspector.get_indexes("commerce_purchase_assets")} == {
        "ix_commerce_purchase_asset_purchase",
        "uq_commerce_purchase_asset",
    }
    engine.dispose()

    command.downgrade(config, "b1c2d3e4f5a6")
    engine = create_engine(db_url)
    assert "commerce_purchase_access" not in inspect(engine).get_table_names()
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(db_url)
    assert {"commerce_purchase_access", "commerce_purchase_assets"} <= set(
        inspect(engine).get_table_names()
    )
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)


def test_signed_payer_digest_migration_is_exact_and_reversible() -> None:
    """The signed payer lookup can be added and removed without losing access rows."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as file:
        db_path = file.name
    db_url = sqlite_url_for_path(db_path)
    config = alembic_config(db_url)
    command.upgrade(config, "a9b0c1d2e3f4")
    engine = create_engine(db_url)
    assert "payer_email_digest" not in {
        column["name"] for column in inspect(engine).get_columns("commerce_purchase_access")
    }
    engine.dispose()

    command.upgrade(config, "b0c1d2e3f4a5")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert "payer_email_digest" in {
        column["name"] for column in inspector.get_columns("commerce_purchase_access")
    }
    assert "ix_commerce_purchase_access_payer_email" in {
        index["name"] for index in inspector.get_indexes("commerce_purchase_access")
    }
    engine.dispose()

    command.downgrade(config, "a9b0c1d2e3f4")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert "payer_email_digest" not in {
        column["name"] for column in inspector.get_columns("commerce_purchase_access")
    }
    assert "ix_commerce_purchase_access_payer_email" not in {
        index["name"] for index in inspector.get_indexes("commerce_purchase_access")
    }
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)


def test_outcome_registry_migration_is_exact_and_reversible() -> None:
    """The outcome registry owns one immutable revision table and two indexes."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as file:
        db_path = file.name
    db_url = sqlite_url_for_path(db_path)
    config = alembic_config(db_url)
    command.upgrade(config, "c2d3e4f5a6b7")
    engine = create_engine(db_url)
    assert "outcome_registry_revisions" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert [column["name"] for column in inspector.get_columns("outcome_registry_revisions")] == [
        "row_id",
        "owner_id",
        "registry_id",
        "revision",
        "context_of_use",
        "registry_sha256",
        "registry_json",
        "created_at",
    ]
    assert {index["name"] for index in inspector.get_indexes("outcome_registry_revisions")} == {
        "ix_outcome_registry_owner_context",
        "uq_outcome_registry_owner_id_revision",
    }
    assert inspector.get_unique_constraints("outcome_registry_revisions") == []
    engine.dispose()

    command.downgrade(config, "c2d3e4f5a6b7")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "outcome_registry_revisions" not in tables
    assert "commerce_purchase_access" in tables


def test_measure_qualification_migration_is_exact_and_reversible() -> None:
    """The measure pipeline owns one immutable revision table and three indexes."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as file:
        db_path = file.name
    db_url = sqlite_url_for_path(db_path)
    config = alembic_config(db_url)
    command.upgrade(config, "c5d6e7f8a9b0")
    engine = create_engine(db_url)
    assert "measure_qualification_revisions" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert [
        column["name"] for column in inspector.get_columns("measure_qualification_revisions")
    ] == [
        "row_id",
        "owner_id",
        "measure_qualification_id",
        "revision",
        "qualification_id",
        "context_of_use",
        "revision_sha256",
        "revision_json",
        "created_at",
    ]
    assert {
        index["name"] for index in inspector.get_indexes("measure_qualification_revisions")
    } == {
        "ix_measure_qualification_owner_base_claim",
        "ix_measure_qualification_owner_context",
        "uq_measure_qualification_owner_id_revision",
    }
    assert inspector.get_unique_constraints("measure_qualification_revisions") == []
    engine.dispose()

    command.downgrade(config, "c5d6e7f8a9b0")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(db_url)
    assert "measure_qualification_revisions" in inspect(engine).get_table_names()
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "measure_qualification_revisions" not in tables
    assert "outcome_registry_revisions" in tables


def test_generic_store_version_migration_is_exact_and_reversible() -> None:
    """The GenericStore version revision backfills existing rows to 1 and reverses cleanly."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as file:
        db_path = file.name
    db_url = sqlite_url_for_path(db_path)
    config = alembic_config(db_url)
    command.upgrade(config, "d1e2f3a4b5c6")
    engine = create_engine(db_url)
    assert "version" not in {
        column["name"] for column in inspect(engine).get_columns("generic_store")
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO generic_store (engine, entity_type, entity_id, data_json) "
                "VALUES ('eng', 'item', 'k1', '{\"n\": 7}')"
            )
        )
    engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(db_url)
    columns = {column["name"]: column for column in inspect(engine).get_columns("generic_store")}
    assert "version" in columns
    assert columns["version"]["nullable"] is False
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT version, data_json FROM generic_store WHERE entity_id = 'k1'")
        ).fetchone()
    engine.dispose()
    assert row is not None
    assert int(row[0]) == 1
    assert '"n": 7' in str(row[1])

    command.downgrade(config, "d1e2f3a4b5c6")
    engine = create_engine(db_url)
    assert "version" not in {
        column["name"] for column in inspect(engine).get_columns("generic_store")
    }
    with engine.begin() as conn:
        preserved = conn.execute(
            text("SELECT data_json FROM generic_store WHERE entity_id = 'k1'")
        ).fetchone()
    engine.dispose()
    assert preserved is not None
    assert '"n": 7' in str(preserved[0])

    command.upgrade(config, "head")
    engine = create_engine(db_url)
    assert "version" in {column["name"] for column in inspect(engine).get_columns("generic_store")}
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)


def test_user_statistics_migration_is_append_only_and_reversible() -> None:
    """The snapshot revision adds a table whose rows SQLite refuses to change, and removes it."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = sqlite_url_for_path(db_path)
    cfg = alembic_config(db_url)
    command.upgrade(cfg, "e2f3a4b5c6d7")
    engine = create_engine(db_url)
    assert "user_statistics_snapshots" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(cfg, "c3d4e5f6a7b9")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO user_statistics_snapshots VALUES "
                "('2026-12-04', '2026-12-04 00:15:00', 3, 1, 2, 1, 0, 0, 1)"
            )
        )
    refused: list[str] = []
    for statement in (
        "UPDATE user_statistics_snapshots SET accounts_total = 4, accounts_external = 3",
        "DELETE FROM user_statistics_snapshots",
    ):
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except DatabaseError as exc:
            refused.append(str(exc))
    with engine.connect() as conn:
        kept = conn.execute(text("SELECT accounts_total FROM user_statistics_snapshots")).scalar()
    engine.dispose()
    assert len(refused) == 2
    assert all("append-only" in message for message in refused)
    assert kept == 3

    command.downgrade(cfg, "e2f3a4b5c6d7")
    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        triggers = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'user_stat%'")
        ).fetchall()
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "user_statistics_snapshots" not in tables
    assert triggers == []


def test_notification_and_nullable_alignment_migration_round_trip() -> None:
    """Revision f9a0b1c2d3e4 aligns notifications, backfills NULLs, passes check, and reverses."""
    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-align-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "align.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "c3d4e5f6a7b9")

        engine = create_engine(db_url)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, display_name, password_hash, created_at, is_active) "
                    "VALUES ('u_align_01', 'align@example.invalid', 'Align User', 'hash', "
                    "'2026-12-14 00:00:00', 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO notifications "
                    "(id, user_id, channel, title, body, is_read, created_at, read_at) "
                    "VALUES ('n_align_01', 'u_align_01', 'in_app', 'Existing', 'Body', 0, "
                    "'2026-12-14 00:00:00', NULL)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO generic_store "
                    "(engine, entity_type, entity_id, user_id, data_json, version, "
                    "created_at, updated_at) "
                    "VALUES ('eng', 'item', 'null_row', 'u_align_01', NULL, 1, NULL, NULL)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO notification_escalation_policies "
                    "(id, user_id, name, stages_json, created_at) "
                    "VALUES ('ep_01', 'u_align_01', 'Default', NULL, NULL)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO questionnaire_responses "
                    "(id, template_id, session_id, user_id, timing, responses_json, submitted_at) "
                    "VALUES ('qr_01', 'tpl', 'sess_1', 'u_align_01', 'pre', NULL, NULL)"
                )
            )
        engine.dispose()

        with pytest.raises(CommandError, match="not up to date"):
            command.check(cfg)

        command.upgrade(cfg, "head")
        command.check(cfg)

        engine = create_engine(db_url)
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"notification_preferences", "notification_rules"} <= tables
        notif_cols = {col["name"]: col for col in inspector.get_columns("notifications")}
        assert {
            "template_id",
            "channels_json",
            "priority",
            "status",
            "category",
            "metadata_json",
            "dismissed_at",
        } <= set(notif_cols)
        assert notif_cols["dismissed_at"]["nullable"] is True
        for col_name in (
            "template_id",
            "channels_json",
            "priority",
            "status",
            "category",
            "metadata_json",
        ):
            assert notif_cols[col_name]["nullable"] is False

        gs_cols = {col["name"]: col for col in inspector.get_columns("generic_store")}
        for col_name in ("data_json", "created_at", "updated_at"):
            assert gs_cols[col_name]["nullable"] is False
        ep_cols = {
            col["name"]: col for col in inspector.get_columns("notification_escalation_policies")
        }
        for col_name in ("stages_json", "created_at"):
            assert ep_cols[col_name]["nullable"] is False
        qr_cols = {col["name"]: col for col in inspector.get_columns("questionnaire_responses")}
        for col_name in ("responses_json", "submitted_at"):
            assert qr_cols[col_name]["nullable"] is False

        assert "uq_gs_entity" in {idx["name"] for idx in inspector.get_indexes("generic_store")}
        assert {"ix_qr_session", "ix_qr_user_ts"} <= {
            idx["name"] for idx in inspector.get_indexes("questionnaire_responses")
        }
        assert "ix_notif_user_read" in {
            idx["name"] for idx in inspector.get_indexes("notifications")
        }
        assert "ix_notification_rules_user_active" in {
            idx["name"] for idx in inspector.get_indexes("notification_rules")
        }
        assert "ix_commerce_purchase_access_payer_email" in {
            idx["name"] for idx in inspector.get_indexes("commerce_purchase_access")
        }
        assert "uq_body_profile_digest" in {
            idx["name"] for idx in inspector.get_indexes("body_profile_revisions")
        }
        assert "uq_context_event_digest" in {
            idx["name"] for idx in inspector.get_indexes("context_events")
        }
        qr_fks = {
            fk["referred_table"] for fk in inspector.get_foreign_keys("questionnaire_responses")
        }
        assert qr_fks == {"users"}

        with engine.connect() as conn:
            notif_row = conn.execute(
                text(
                    "SELECT template_id, channels_json, priority, status, category, metadata_json, "
                    "dismissed_at FROM notifications WHERE id = 'n_align_01'"
                )
            ).fetchone()
            gs_row = conn.execute(
                text(
                    "SELECT data_json, created_at, updated_at FROM generic_store "
                    "WHERE entity_id = 'null_row'"
                )
            ).fetchone()
            ep_row = conn.execute(
                text(
                    "SELECT stages_json, created_at FROM notification_escalation_policies "
                    "WHERE id = 'ep_01'"
                )
            ).fetchone()
            qr_row = conn.execute(
                text(
                    "SELECT responses_json, submitted_at FROM questionnaire_responses "
                    "WHERE id = 'qr_01'"
                )
            ).fetchone()
        engine.dispose()

        assert notif_row == ("", '["in_app"]', "normal", "delivered", "system", "{}", None)
        assert (
            gs_row is not None
            and gs_row[0] == "{}"
            and gs_row[1] is not None
            and gs_row[2] is not None
        )
        assert ep_row is not None and ep_row[0] == "[]" and ep_row[1] is not None
        assert qr_row is not None and qr_row[0] == "{}" and qr_row[1] is not None

        command.downgrade(cfg, "c3d4e5f6a7b9")
        engine = create_engine(db_url)
        down_inspector = inspect(engine)
        down_tables = set(down_inspector.get_table_names())
        down_notif_cols = {col["name"] for col in down_inspector.get_columns("notifications")}
        engine.dispose()
        assert "notification_preferences" not in down_tables
        assert "notification_rules" not in down_tables
        assert down_notif_cols == {
            "id",
            "user_id",
            "channel",
            "title",
            "body",
            "is_read",
            "created_at",
            "read_at",
        }

        command.upgrade(cfg, "head")
        command.check(cfg)


def test_notification_alignment_migration_runs_on_a_database_the_application_has_started_on() -> (
    None
):
    """A served database already holds the tables the application created for its models.

    ``init_db`` runs ``create_all`` at every start, so after the previous head a production
    database has ``notification_preferences`` and ``notification_rules`` without any
    migration having created them. The revision must still apply, add the columns that
    ``create_all`` cannot add to an existing table, and leave nothing for a further migration.
    """
    from fluctara.db.models import Base

    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-started-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "started.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "c3d4e5f6a7b9")

        engine = create_engine(db_url)
        Base.metadata.create_all(bind=engine)
        started = inspect(engine)
        assert {"notification_preferences", "notification_rules"} <= set(started.get_table_names())
        assert "template_id" not in {c["name"] for c in started.get_columns("notifications")}
        engine.dispose()

        command.upgrade(cfg, "f9a0b1c2d3e4")

        engine = create_engine(db_url)
        migrated = inspect(engine)
        columns = {c["name"] for c in migrated.get_columns("notifications")}
        indexes = {i["name"] for i in migrated.get_indexes("notification_rules")}
        engine.dispose()
        assert {
            "template_id",
            "channels_json",
            "priority",
            "status",
            "category",
            "metadata_json",
            "dismissed_at",
        } <= columns
        assert "ix_notification_rules_user_active" in indexes
        command.upgrade(cfg, "head")
        command.check(cfg)


def test_blinded_study_columns_are_added_once_and_removed_on_downgrade() -> None:
    """Revision b7c8d9e0f1a2 adds both sealed columns, tolerates them present, and reverses."""
    from fluctara.db.models import Base

    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-blinded-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "blinded.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "f9a0b1c2d3e4")

        def columns() -> tuple[set[str], set[str]]:
            """Return the study and period column names."""
            engine = create_engine(db_url)
            found = inspect(engine)
            names = (
                {c["name"] for c in found.get_columns("self_tracking_studies")},
                {c["name"] for c in found.get_columns("self_tracking_periods")},
            )
            engine.dispose()
            return names

        studies, periods = columns()
        assert "allocation_json" not in studies and "playback_json" not in periods
        command.upgrade(cfg, "b7c8d9e0f1a2")
        studies, periods = columns()
        assert "allocation_json" in studies and "playback_json" in periods
        command.upgrade(cfg, "head")
        command.check(cfg)
        command.downgrade(cfg, "f9a0b1c2d3e4")
        studies, periods = columns()
        assert "allocation_json" not in studies and "playback_json" not in periods

    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-blinded-started-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "started.db"))
        cfg = alembic_config(db_url)
        engine = create_engine(db_url)
        Base.metadata.create_all(bind=engine)
        engine.dispose()
        command.stamp(cfg, "f9a0b1c2d3e4")
        command.upgrade(cfg, "head")
        command.check(cfg)


def test_the_first_download_time_is_added_once_and_removed_on_downgrade() -> None:
    """Revision c8d9e0f1a2b3 adds the column, tolerates it present or absent, and reverses."""

    def columns(db_url: str) -> set[str]:
        """Return the column names of the purchased files."""
        engine = create_engine(db_url)
        names = {c["name"] for c in inspect(engine).get_columns("commerce_purchase_assets")}
        engine.dispose()
        return names

    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-download-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "download.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "b7c8d9e0f1a2")
        before = columns(db_url)
        assert "first_download_at" not in before
        command.upgrade(cfg, "c8d9e0f1a2b3")
        assert columns(db_url) == before | {"first_download_at"}
        command.stamp(cfg, "b7c8d9e0f1a2")
        command.upgrade(cfg, "c8d9e0f1a2b3")
        assert columns(db_url) == before | {"first_download_at"}
        command.downgrade(cfg, "b7c8d9e0f1a2")
        assert columns(db_url) == before
        command.stamp(cfg, "c8d9e0f1a2b3")
        command.downgrade(cfg, "b7c8d9e0f1a2")
        assert columns(db_url) == before


def test_the_withdrawal_table_is_created_once_and_dropped_on_downgrade() -> None:
    """Revision d9e0f1a2b3c4 tolerates a table that the application already created."""

    def shape(db_url: str) -> tuple[bool, set[str]]:
        """Return whether the table exists, and its index names."""
        engine = create_engine(db_url)
        found = inspect(engine).has_table("commerce_withdrawals")
        names = (
            {str(i["name"]) for i in inspect(engine).get_indexes("commerce_withdrawals")}
            if found
            else set()
        )
        engine.dispose()
        return found, names

    complete = (True, {"uq_commerce_withdrawal_id", "ix_commerce_withdrawal_email"})
    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-withdrawal-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "withdrawal.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "c8d9e0f1a2b3")
        assert shape(db_url) == (False, set())
        command.upgrade(cfg, "d9e0f1a2b3c4")
        assert shape(db_url) == complete
        command.stamp(cfg, "c8d9e0f1a2b3")
        command.upgrade(cfg, "d9e0f1a2b3c4")
        assert shape(db_url) == complete
        command.downgrade(cfg, "c8d9e0f1a2b3")
        assert shape(db_url) == (False, set())
        command.stamp(cfg, "d9e0f1a2b3c4")
        command.downgrade(cfg, "c8d9e0f1a2b3")
        assert shape(db_url) == (False, set())


def test_a_downgrade_without_the_blinded_study_columns_changes_nothing() -> None:
    """A database stamped with b7c8d9e0f1a2 but without its columns still goes back."""
    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-unblinded-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "unblinded.db"))
        cfg = alembic_config(db_url)
        command.upgrade(cfg, "f9a0b1c2d3e4")
        engine = create_engine(db_url)
        before = inspect(engine).get_columns("self_tracking_studies")
        command.stamp(cfg, "b7c8d9e0f1a2")
        command.downgrade(cfg, "f9a0b1c2d3e4")
        after = inspect(engine).get_columns("self_tracking_studies")
        with engine.connect() as conn:
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        engine.dispose()
    assert [c["name"] for c in after] == [c["name"] for c in before]
    assert revision == "f9a0b1c2d3e4"


def test_the_alignment_migration_accepts_a_database_the_application_created() -> None:
    """Tables that already carry every notification column are aligned without a second copy."""
    from fluctara.db.models import Base

    with tempfile.TemporaryDirectory(prefix="fluctara-alembic-current-") as temp_dir:
        db_url = sqlite_url_for_path(str(Path(temp_dir) / "current.db"))
        cfg = alembic_config(db_url)
        engine = create_engine(db_url)
        Base.metadata.create_all(bind=engine)
        before = {c["name"] for c in inspect(engine).get_columns("notifications")}
        command.stamp(cfg, "c3d4e5f6a7b9")
        command.upgrade(cfg, "f9a0b1c2d3e4")
        after = [c["name"] for c in inspect(engine).get_columns("notifications")]
        engine.dispose()
        assert set(after) == before and len(after) == len(before)
        command.upgrade(cfg, "head")
        command.check(cfg)


def test_check_alembic_drift_cli_reports_clean_and_drifted_revisions(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The Alembic drift gate CLI exits 0 at head and 1 with diagnostics on drifted revisions."""
    assert check_alembic_drift.main(["--revision", "882bcf62f48f"]) == 1
    captured = capsys.readouterr()
    assert "Alembic schema drift detected at revision 882bcf62f48f" in captured.err

    script_path = Path(check_alembic_drift.__file__).resolve()
    saved_argv = sys.argv[:]
    try:
        sys.argv = [str(script_path)]
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(script_path), run_name="__main__")
        assert exit_info.value.code == 0
    finally:
        sys.argv = saved_argv

    repo_root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{repo_root / 'src'}{os.pathsep}{repo_root}"
    drift_proc = subprocess.run(
        [sys.executable, str(script_path), "--revision", "882bcf62f48f"],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert drift_proc.returncode == 1
    assert "Alembic schema drift detected" in drift_proc.stderr
