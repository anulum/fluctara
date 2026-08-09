# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability Migration
"""Add durable operational observations, incidents and reconciliation.

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b4c5d6e7f8a9"
down_revision = "a3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the privacy-minimised operational control-plane tables."""

    op.create_table(
        "operational_observations",
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("signal", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("correlation_sha256", sa.String(64), nullable=False),
        sa.Column("trace_sha256", sa.String(64), nullable=True),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("alert_id", sa.String(64), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_operational_observation_replay",
        "operational_observations",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_operational_observation_dashboard",
        "operational_observations",
        ["owner_id", "domain", "occurred_at"],
    )
    op.create_index(
        "ix_operational_observation_retention",
        "operational_observations",
        ["owner_id", "expires_at"],
    )
    op.create_table(
        "operational_alerts",
        sa.Column("alert_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("incident_sha256", sa.String(64), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("signal", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_operational_alert_incident",
        "operational_alerts",
        ["owner_id", "incident_sha256"],
        unique=True,
    )
    op.create_index(
        "ix_operational_alert_dashboard", "operational_alerts", ["owner_id", "domain", "state"]
    )
    op.create_table(
        "operational_pages",
        sa.Column("page_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("alert_id", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("uq_operational_page_alert", "operational_pages", ["alert_id"], unique=True)
    op.create_index(
        "ix_operational_page_dashboard", "operational_pages", ["owner_id", "state", "created_at"]
    )
    op.create_table(
        "operational_projections",
        sa.Column("projection_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("projection_key_sha256", sa.String(64), nullable=False),
        sa.Column("state_sha256", sa.String(64), nullable=False),
        sa.Column("observed_count", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_operational_projection_identity",
        "operational_projections",
        ["owner_id", "domain", "projection_key_sha256"],
        unique=True,
    )
    op.create_index(
        "ix_operational_projection_dashboard", "operational_projections", ["owner_id", "domain"]
    )
    op.create_table(
        "operational_reconciliations",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_operational_reconciliation_replay",
        "operational_reconciliations",
        ["owner_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only the operational observability schema."""

    op.drop_table("operational_reconciliations")
    op.drop_table("operational_projections")
    op.drop_table("operational_pages")
    op.drop_table("operational_alerts")
    op.drop_table("operational_observations")
