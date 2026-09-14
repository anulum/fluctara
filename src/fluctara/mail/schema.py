# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Schema
"""SQLite schema constants for the durable mail subsystem."""

from __future__ import annotations

MAIL_SCHEMA_VERSION = 3

MAIL_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS schema_version (
    component TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_identities (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL UNIQUE,
    from_email TEXT NOT NULL,
    reply_to_email TEXT,
    display_name TEXT NOT NULL,
    transport TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_templates (
    id TEXT PRIMARY KEY,
    key TEXT NOT NULL,
    class TEXT NOT NULL,
    locale TEXT NOT NULL DEFAULT 'en',
    subject_template TEXT NOT NULL,
    text_template TEXT NOT NULL,
    html_template TEXT,
    required_variables_json TEXT NOT NULL DEFAULT '[]',
    legal_basis TEXT NOT NULL,
    requires_consent INTEGER NOT NULL DEFAULT 0,
    requires_unsubscribe INTEGER NOT NULL DEFAULT 0,
    approved INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(key, locale)
);

CREATE TABLE IF NOT EXISTS mail_preferences (
    user_id TEXT PRIMARY KEY,
    security_enabled INTEGER NOT NULL DEFAULT 1,
    account_enabled INTEGER NOT NULL DEFAULT 1,
    billing_enabled INTEGER NOT NULL DEFAULT 1,
    product_notice_enabled INTEGER NOT NULL DEFAULT 1,
    digest_enabled INTEGER NOT NULL DEFAULT 0,
    research_enabled INTEGER NOT NULL DEFAULT 0,
    marketing_enabled INTEGER NOT NULL DEFAULT 0,
    preferred_locale TEXT NOT NULL DEFAULT 'en',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_consents (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,
    granted INTEGER NOT NULL,
    source TEXT NOT NULL,
    consent_text_hash TEXT,
    ip_address TEXT,
    user_agent TEXT,
    created_at TEXT NOT NULL,
    withdrawn_at TEXT,
    UNIQUE(user_id, purpose, created_at)
);

CREATE INDEX IF NOT EXISTS idx_mail_consents_email_purpose
    ON mail_consents(email, purpose, created_at DESC);

CREATE TABLE IF NOT EXISTS mail_suppressions (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    scope TEXT NOT NULL,
    reason TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT,
    UNIQUE(email, scope)
);

CREATE TABLE IF NOT EXISTS mail_unsubscribe_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    lookup_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    created_at TEXT NOT NULL,
    source_outbox_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_mail_unsubscribe_context
    ON mail_unsubscribe_tokens(user_id, email, purpose, consumed_at, expires_at);

CREATE TABLE IF NOT EXISTS mail_unsubscribe_events (
    id TEXT PRIMARY KEY,
    token_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,
    event_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY(token_id) REFERENCES mail_unsubscribe_tokens(id)
);

CREATE TABLE IF NOT EXISTS mail_outbox (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    to_email TEXT NOT NULL,
    sender_role TEXT NOT NULL,
    from_email TEXT NOT NULL,
    reply_to_email TEXT,
    template_key TEXT NOT NULL,
    template_version INTEGER NOT NULL,
    class TEXT NOT NULL,
    locale TEXT NOT NULL,
    subject TEXT NOT NULL,
    text_body TEXT,
    html_body TEXT,
    body_hash TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',
    priority INTEGER NOT NULL DEFAULT 100,
    scheduled_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT,
    provider_message_id TEXT,
    sent_at TEXT,
    delivered_at TEXT,
    bounced_at TEXT,
    complained_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mail_outbox_status_schedule
    ON mail_outbox(status, scheduled_at, priority);

CREATE INDEX IF NOT EXISTS idx_mail_outbox_to_email_sent
    ON mail_outbox(to_email, sent_at);

CREATE TABLE IF NOT EXISTS mail_events (
    id TEXT PRIMARY KEY,
    outbox_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    provider_event_id TEXT,
    payload_hash TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(outbox_id) REFERENCES mail_outbox(id)
);
"""

UPSERT_SCHEMA_VERSION_SQL = """
INSERT INTO schema_version (component, version, applied_at)
VALUES ('mail', ?, ?)
ON CONFLICT(component) DO UPDATE SET
    version = excluded.version,
    applied_at = excluded.applied_at
"""
