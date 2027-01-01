<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — sdk documentation
-->

# White-Label SDK & Developer Portal

This page describes the legacy white-label SDK suite and developer portal code. These are compatibility surfaces (the developer portal is in memory), not an active third-party clinical integration or a durable service credential authority. For the separate tenant-bound, hash-only service-key contract, see [Service Integration Contracts](integration-contracts.md). A service key from that contract does not authenticate these SDK routes, and an SDK key does not authenticate the service contract.

## SDK Suite

**Module:** `src/fluctara/api/v1/sdk.py` **Prefix:** `/api/v1/sdk`

The SDK suite models tiered licensing, clinician/patient management and embeddable widgets. It does not establish a production integration, clinician credential or qualified clinical use.

**Storage.** The routes use `fluctara.sdk.orm_store.ORMSDKSuiteStore` on the application database:

- every worker sees the same organisations and keys, and they survive a restart;
- each record is owned by the account that registered its organisation, and another account's records answer 404;
- rows are sealed at rest (AES-GCM) when `FLUCTARA_PHI_ENCRYPTION_KEY` is set, and PHI writes fail closed in production without it;
- licence caps (clinicians, patients) are taken atomically, so concurrent requests cannot exceed them;
- `POST /organizations/{org_id}/license/upgrade`
  replaces the licence and immediately invalidates the old key.
- account export and erasure cover the records through the rights component `CMP-GENERIC` (manifest `2026-11-26.1`), without the licence key in the export.

### SDK Admin

In SDK Admin, enter the organisation name and contact email, select a
license tier and choose Register. Each card shows the saved name, contact
and organisation ID. Open Change license on the intended card, select the
new tier and acknowledge that replacement immediately invalidates the
current key. Even choosing the same tier rotates the key. The panel keeps
keys out of the page. If a save cannot be confirmed, check the organisation
and its license before trying again.

For `POST /organizations`, send `name`, `contact_email`, optional
`branding` and optional `tier` (default `trial`). Unknown fields and
tiers return 422. Use `POST /organizations/{org_id}/license/upgrade`
with the `tier` query parameter. An invalid tier leaves the current key
active. Required names, identifiers, widget types and events must contain
non-whitespace text. Contact and clinician addresses need a local part
and domain separated by one @ without spaces. Branding, widget settings
and usage metadata accept only finite JSON numbers, including inside lists.

To verify the dashboard locally with the browser extra and Chromium, run
`python -m pytest tests/e2e/qualify_sdk_admin.py --timeout=600`.

### License Tiers

| Tier           | Clinicians | Patients | Branding | API | White-label | Analytics |
|----------------|------------|----------|----------|-----|-------------|-----------|
| `trial`        | 1          | 5        | ✗        | ✗   | ✗           | ✗         |
| `basic`        | 3          | 50       | ✗        | ✓   | ✗           | ✓         |
| `professional` | 10         | 200      | ✓        | ✓   | ✓           | ✓         |
| `enterprise`   | 50         | 2,000    | ✓        | ✓   | ✓           | ✓         |
| `unlimited`    | 999        | 99,999   | ✓        | ✓   | ✓           | ✓         |

### Widget Types

Eight embeddable widget types are available for licensed integrations:

- `session_player` — Full session player with protocol selection
- `quick_start` — One-tap session launcher
- `protocol_selector` — Protocol browser and picker
- `biometrics_display` — Real-time biometric readout
- `progress_tracker` — Session history and streak tracking
- `schedule_calendar` — Session scheduling calendar
- `outcomes_chart` — Clinical outcome visualisation
- `patient_list` — Patient roster for clinicians

## Developer Portal

**Module:** `src/fluctara/sdk/portal.py`

The `DeveloperPortal` provides API key lifecycle management, usage analytics, documentation indexing, and sandbox request simulation for SDK consumers.

### API Key Management

Keys are generated with a recognisable prefix (`fl_sand_` for sandbox, `fl_prod_` for production) and a 24-byte random hex suffix. Only the SHA-256 hash of the key is stored — the raw key is returned once at creation time and cannot be recovered.

| Method                                                      | Returns         | Description                                                                                                                                                                                       |
|-------------------------------------------------------------|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `create_key(org_id, name, environment, scopes, rate_limit)` | `(APIKey, str)` | Creates a new API key. Returns the key metadata and the raw key string. `environment` is `sandbox` or `production`. `scopes` defaults to `["read"]`. `rate_limit` defaults to 1000 requests/hour. |
| `list_keys(org_id)`                                         | `list[dict]`    | Lists all non-revoked keys for an organisation.                                                                                                                                                   |
| `revoke_key(key_id)`                                        | `bool`          | Marks an existing key revoked in this portal instance. Returns false for an unknown key.                                                                                                          |
| `validate_key(raw_key)`                                     | `APIKey | None` | Validates a raw API key against stored hashes. Updates `last_used_at` on success. Returns `None` for invalid or revoked keys.                                                                     |

### APIKey Fields

| Field         | Type        | Description                                              |
|---------------|-------------|----------------------------------------------------------|
| `key_id`      | str         | Unique identifier for the key                            |
| `org_id`      | str         | Organisation that owns the key                           |
| `name`        | str         | Human-readable label (e.g., "Production Backend")        |
| `prefix`      | str         | First 8 characters of the raw key (safe to display)      |
| `key_hash`    | str         | SHA-256 hash of the full key (stored, never the raw key) |
| `environment` | str         | `sandbox` or `production`                                |
| `status`      | str         | `active`, `revoked`, or `expired`                        |
| `scopes`      | list\[str\] | Granted permission scopes (e.g., `["read", "write"]`)    |
| `rate_limit`  | int         | Stored requests-per-hour setting for the key              |

The portal stores `scopes` and `rate_limit` as metadata. The sandbox check uses key status and environment.

### Usage Tracking

Use `record_usage()` to append a request outcome. The summary aggregates the organisation's
entire in-memory history. Its `period` argument supplies a label.

The `UsageSummary` includes:

- **total_requests** — Total recorded requests for the organisation
- **success_count** — 2xx/3xx responses
- **error_count** — Recorded responses outside 2xx/3xx
- **avg_latency_ms** — Mean response time
- **top_endpoints** — Top 10 most-called endpoints with counts
- **by_key** — Request counts broken down by API key

### Documentation Index

The portal exposes 10 documentation sections in order:

1. Getting Started
2. Authentication
3. Sessions API
4. Protocols API
5. EVS Scoring
6. Biometrics API
7. Webhooks
8. Error Handling
9. Rate Limits
10. Embeddable Widgets

Each section has a `slug` (URL-friendly identifier), `title`, and `content_url` pointing to the rendered documentation.

### Sandbox Mode

The `sandbox_request()` method validates a sandbox API key and simulates an API request without touching production data:

``` python
from fluctara.sdk.portal import DeveloperPortal

portal = DeveloperPortal()
key, raw = portal.create_key("org_abc", "Test Key", environment="sandbox")

result = portal.sandbox_request(raw, "/api/v1/sessions", method="GET")
# {"ok": True, "environment": "sandbox", "org_id": "org_abc", "simulated": True}
```

Production keys are rejected in sandbox mode. Invalid keys return `{"ok": False, "error": "invalid_key"}`.
