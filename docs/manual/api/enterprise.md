<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — enterprise documentation
-->

# Enterprise, Multi-Tenant & Membership

This page covers three related API groups: enterprise healthcare operations, multi-tenant management, and membership tier gating.

## Enterprise & Telehealth

**Module:** `src/fluctara/api/v1/enterprise.py` **Prefix:** `/api/v1/enterprise`

All enterprise endpoints require authentication via `Authorization: Bearer <token>` header.

### Organisation

| Method | Path                     | Request Model      | Description                                                                                                                                         |
|--------|--------------------------|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/organization`          | `CreateOrgRequest` | Create a new organisation (clinic, hospital, research institution). Accepts name, admin email, organisation type, HIPAA BAA status, and seat count. |
| GET    | `/organization/{org_id}` | ---                | Retrieve an organisation by ID. Returns 404 if not found.                                                                                           |

### Provider

| Method | Path                      | Request Model           | Description                                                                                                                                                          |
|--------|---------------------------|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/provider`               | `CreateProviderRequest` | Register a healthcare provider within an organisation. Accepts credentials list, optional NPI number, and specialities. Returns 404 if the organisation is not found. |
| GET    | `/provider/{provider_id}` | ---                     | Retrieve a provider profile by ID. Returns 404 if not found.                                                                                                         |

### Telehealth

| Method | Path                                     | Request Model              | Description                                                                                                                                                                                                   |
|--------|------------------------------------------|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/telehealth/session`                    | `TelehealthSessionRequest` | Create a telehealth session between a provider and patient. Accepts session type (`therapy`, `assessment`, etc.), optional scheduled time, and duration in minutes. Returns 404 if the provider is not found. |
| GET    | `/telehealth/session/{session_id}`       | ---                        | Retrieve a telehealth session by ID. Returns 404 if not found.                                                                                                                                                |
| POST   | `/telehealth/session/{session_id}/start` | ---                        | Start a scheduled telehealth session. Transitions the session state to active. Returns 404 if the session is not found.                                                                                       |

### EHR Integration

| Method | Path           | Request Model       | Description                                                                                                                                                                                                                             |
|--------|----------------|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/ehr/connect` | `EHRConnectRequest` | Connect an organisation to an external EHR system via FHIR. Accepts `ehr_system` identifier, OAuth client credentials, and FHIR endpoint URL. Returns 400 on invalid configuration, 403 if the organisation has not signed a HIPAA BAA. |
| GET    | `/ehr/systems` | ---                 | List supported EHR systems and their integration status.                                                                                                                                                                                |
| POST   | `/ehr/export`  | `EHRExportRequest`  | Export patient data from the connected EHR for a date range. Supports `fhir` and `csv` export formats. Returns 400 on invalid parameters.                                                                                               |

### HIPAA & Analytics

| Method | Path                            | Request Model | Description                                                                                                                                                          |
|--------|---------------------------------|---------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/hipaa/compliance-checklist`   | ---           | Retrieve the HIPAA compliance checklist for the organisation, listing required safeguards and their current status.                                                  |
| GET    | `/analytics/dashboard/{org_id}` | ---           | Retrieve aggregate analytics for an organisation including session counts, provider utilisation, and patient outcomes. Returns 404 if the organisation is not found. |

### Enterprise Request Models

**CreateOrgRequest:**

``` json
{
  "name": "NeuroWell Clinic",
  "org_type": "clinic",
  "admin_email": "admin@neurowell.com",
  "hipaa_baa_signed": true,
  "seats": 25
}
```

Supported `org_type` values: `clinic`, `hospital`, `research`, `telehealth`.

**CreateProviderRequest:**

``` json
{
  "org_id": "org_abc123",
  "name": "Dr. Sarah Chen",
  "email": "s.chen@neurowell.com",
  "credentials": ["MD", "PhD"],
  "npi_number": "1234567890",
  "specialties": ["neurology", "sleep medicine"]
}
```

**TelehealthSessionRequest:**

``` json
{
  "provider_id": "prov_abc123",
  "patient_id": "pat_xyz789",
  "session_type": "therapy",
  "scheduled_time": "2026-03-25T14:00:00Z",
  "duration_minutes": 50
}
```

**EHRConnectRequest:**

``` json
{
  "org_id": "org_abc123",
  "ehr_system": "epic",
  "client_id": "fluctara_client_id",
  "client_secret": "secret",
  "fhir_endpoint": "https://fhir.epic.com/interconnect-fhir-oauth/api/FHIR/R4"
}
```

**EHRExportRequest:**

``` json
{
  "patient_id": "pat_xyz789",
  "date_start": "2026-01-01",
  "date_end": "2026-03-25",
  "format": "fhir"
}
```

## Multi-Tenant Management

**Module:** `src/fluctara/api/v1/multitenant.py` **Prefix:** `/api/v1/tenants`

### Tenant CRUD

| Method | Path           | Request Model         | Description                                                                                                                                          |
|--------|----------------|-----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/`            | `CreateTenantRequest` | Create a new tenant. Accepts name, URL slug, plan tier, and owner user ID. The slug must be unique across all tenants.                               |
| GET    | `/`            | ---                   | List all tenants.                                                                                                                                    |
| GET    | `/{tenant_id}` | ---                   | Retrieve a tenant by ID. Returns 404 if not found.                                                                                                   |
| PATCH  | `/{tenant_id}` | `UpdateTenantRequest` | Update tenant properties. Accepts partial updates for name, branding configuration, and custom domain. A `plan` is refused with 403. Returns 404 if the tenant is not found. |
| DELETE | `/{tenant_id}` | ---                   | Delete a tenant and all associated data; only an owner may (403 for an admin). Returns 404 if not found. |

### Members

| Method | Path                                  | Request Model      | Description                                                                                       |
|--------|---------------------------------------|--------------------|---------------------------------------------------------------------------------------------------|
| POST   | `/{tenant_id}/members`                | `AddMemberRequest` | Add a user as a member of a tenant with a specified role. Returns 404 if the tenant is not found. |
| GET    | `/{tenant_id}/members`                | ---                | List all members of a tenant.                                                                     |
| DELETE | `/{tenant_id}/members/{user_id}`      | ---                | Remove a member from a tenant.                                                                    |
| PATCH  | `/{tenant_id}/members/{user_id}/role` | ---                | Update a member's role within a tenant. Accepts `role` as a query parameter.                      |

The roles are `owner`, `admin` and `member`; another one is refused with 422. Owners and admins
manage the members, but only an owner gives, changes or removes the role `owner` (403 for an admin).

### Usage & Audit

| Method | Path                 | Request Model | Description                                                                                 |
|--------|----------------------|---------------|---------------------------------------------------------------------------------------------|
| GET    | `/{tenant_id}/usage` | ---           | Retrieve usage metrics for a tenant (sessions, API calls, storage).                         |
| POST   | `/{tenant_id}/usage` | ---           | Record a usage event. Accepts `metric` name and `value` (default 1.0) as query parameters.  |
| GET    | `/{tenant_id}/audit` | ---           | Retrieve the audit log for a tenant. Accepts optional `limit` query parameter (default 50). |

Owners and admins can add a finite delta to a metric. For example,
`POST /api/v1/tenants/{tenant_id}/usage?metric=sessions&value=3` returns
`{"sessions": 3.0}` for a new tenant. A second request without `value`
raises the total to 4. Repeating a request counts it again. A nonfinite
delta or total returns HTTP 422 and leaves the counters and history unchanged.

Owners and members can read the totals and recent usage events. Each
successful increment commits the counters and its audit entry together.
The entry records the actor, metric, delta (`value`) and resulting `total`.
The audit endpoint returns the latest `limit` entries in commit order
(default 50, range 1 to 500). Only the latest 500 usage events are kept.
Older increments still count toward the totals. Both totals and history
survive a restart and are removed when the tenant is deleted.

### Tenant Request Models

**CreateTenantRequest:**

``` json
{
  "name": "Acme Wellness",
  "slug": "acme-wellness",
  "plan": "pro",
  "owner_user_id": "usr_owner123"
}
```

**UpdateTenantRequest:**

``` json
{
  "name": "Acme Wellness Corp",
  "plan": "enterprise",
  "branding": {
    "primary_color": "#2563EB",
    "logo_url": "https://cdn.example.com/logo.png"
  },
  "custom_domain": "app.acmewellness.com"
}
```

All fields are optional; only provided fields are updated.

**AddMemberRequest:**

``` json
{
  "user_id": "usr_member456",
  "role": "admin"
}
```

## Membership & Feature Gating

**Module:** `src/fluctara/api/v1/membership.py` **Prefix:** `/api/v1/membership`

Use the public `/tiers` catalogue to compare prices and limits. The other
four routes require a bearer token. Both check routes evaluate the supplied
tier, which defaults to `FREE`. Use `/access` for the signed-in account.
A catalogue comparison grants no permissions.

Pass a decoded absolute path to `/check/path`, for example
`/api/v1/ssgf/workspace`. Relative paths, full URLs, repeated slashes, dot
segments, backslashes, whitespace, ASCII control characters, percent signs,
query strings and fragments return 422. Encode the query parameter once
when building the request. Without `method`, the strictest method of the
path decides. A well-formed path outside the table of paid routes is open.

Tier names are case-insensitive. An unknown tier returns HTTP 200 with
`error` for a limits lookup or `allowed=false` and `reason` for a check.
All four limit fields are required. A null allowance means no commercial
cap. The history window describes visibility, independently of retention:
the lists of sessions, of the practice history and of recorded analytics
sessions leave older entries out, exports and single entries do not.
Each tier lists the features it adds to the tier below. Enterprise lists
no figures: its `contact` address says where price and limits are agreed.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/tiers` | List tier names, levels, monthly and yearly prices in major currency units, currency codes, limits, added features and the contact for agreed terms. |
| GET | `/limits/{tier_name}` | Return the requested tier spelling and its four declared limits. |
| GET | `/check/feature/{feature}` | Return the feature, tier and comparison result. Unlisted features are open for known tiers. |
| GET | `/check/path` | Return the path, tier and comparison result with the table of paid routes. The optional `method` names one method, or `WS`. |
| GET | `/gates` | Map feature identifiers to lower-case minimum tier names under the gates key. |

### Paid routes

The service checks the plan of the signed-in account before a paid route
runs. `src/fluctara/platform/paid_routes.py` holds the only table, and
`/check/path` compares with the same one.

| Item | Feature | Plan | What asks for it |
|------|---------|------|------------------|
| Cymatics | `tab:cymatics` | Premium | Pattern, spectrum, card and image requests, saving the workspace, `/ws/cymatics` |
| Biofeedback | `tab:biofeedback` | Premium | Starting a closed loop on own readings, also over `/ws/closedloop`; adapting one |
| Analytics | `tab:analytics` | Premium | Metrics, trends, insights, statistics, frequency distribution and charts |
| SCPN workspace | `scpn_live_bridge` | Pro | Initialising, stepping, compiling and reading a run, `/ws/scpn` |
| SSGF workspace | `tab:ssgf` | Pro | Initialising, stepping and reading a run, saving the workspace, `/ws/ssgf` |
| Research export | `research_export` | Pro | Study exports, BIDS and BIDS-NIRS |

A person's own entries never ask for a plan: reading, exporting and
deleting them stays open, as do stopping or resetting a tool, the
demonstration loop, goals, recorded sessions and reference lists.

Without the plan a route answers 402:

``` json
{
  "detail": {
    "code": "membership_required",
    "feature": "tab:cymatics",
    "minimum_tier": "PREMIUM",
    "message": "Cymatics is part of the Premium plan. What you have stored stays yours to read, export and delete."
  }
}
```

A socket accepts, sends the same fields in an `error` frame and closes with
code 1008. `/ws/closedloop` refuses the start of the own loop and stays
open; it asks again every ten seconds while the loop runs, so the loop ends with
the plan, also when its readings arrive over `/ws/devices`. An answer that has
waited longer for the next reading is asked for once more before it ends the
loop. When the payment provider cannot confirm the plan, a route answers
503 and a socket sends `membership_unavailable` and closes with 1013. An
unknown plan is never treated as Free.

### Device allowance

Device integration counts connections instead of routes: none on Free, three
at a time on Premium, any number above. A connection is an account at a
health service, a physical device this server opened, or a sensor whose
frames a browser sends over a socket. Simulated sources never count.

Connecting one more answers 402 with `membership_required` on Free and
`device_limit_reached` when every included connection is in use. The socket
`/ws/devices` sends the same code in an `error` frame, for `connect` and for
the first frame of a new sensor; `/ws/closedloop` does so for `ingest`. Both
stay open. A connection that exists stays when a plan ends. Disconnecting and
reading or deleting stored measurements never ask for a plan.

### Tier Limits Response

``` json
{
  "tier": "pro",
  "sessions_per_week": null,
  "max_duration_min": 120,
  "device_integrations": null,
  "history_days": null
}
```
