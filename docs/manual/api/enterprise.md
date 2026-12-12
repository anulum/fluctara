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

### Organization

| Method | Path                     | Request Model      | Description                                                                                                                                         |
|--------|--------------------------|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/organization`          | `CreateOrgRequest` | Create a new organisation (clinic, hospital, research institution). Accepts name, admin email, organisation type, HIPAA BAA status, and seat count. |
| GET    | `/organization/{org_id}` | ---                | Retrieve an organisation by ID. Returns 404 if not found.                                                                                           |

### Provider

| Method | Path                      | Request Model           | Description                                                                                                                                                          |
|--------|---------------------------|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/provider`               | `CreateProviderRequest` | Register a healthcare provider within an organisation. Accepts credentials list, optional NPI number, and specialties. Returns 404 if the organisation is not found. |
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
| GET    | `/analytics/dashboard/{org_id}` | ---           | Retrieve aggregate analytics for an organisation including session counts, provider utilization, and patient outcomes. Returns 404 if the organisation is not found. |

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
| PATCH  | `/{tenant_id}` | `UpdateTenantRequest` | Update tenant properties. Accepts partial updates for name, plan, branding configuration, and custom domain. Returns 404 if the tenant is not found. |
| DELETE | `/{tenant_id}` | ---                   | Delete a tenant and all associated data. Returns 404 if not found.                                                                                   |

### Members

| Method | Path                                  | Request Model      | Description                                                                                       |
|--------|---------------------------------------|--------------------|---------------------------------------------------------------------------------------------------|
| POST   | `/{tenant_id}/members`                | `AddMemberRequest` | Add a user as a member of a tenant with a specified role. Returns 404 if the tenant is not found. |
| GET    | `/{tenant_id}/members`                | ---                | List all members of a tenant.                                                                     |
| DELETE | `/{tenant_id}/members/{user_id}`      | ---                | Remove a member from a tenant.                                                                    |
| PATCH  | `/{tenant_id}/members/{user_id}/role` | ---                | Update a member's role within a tenant. Accepts `role` as a query parameter.                      |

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

These endpoints expose the tier system that controls access to features, API paths, and UI elements across the platform.

| Method | Path                       | Request Model | Description                                                                                                                                                                                                                            |
|--------|----------------------------|---------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/tiers`                   | ---           | List all membership tiers with their names, display labels, and included features.                                                                                                                                                     |
| GET    | `/limits/{tier_name}`      | ---           | Retrieve the rate limits and quotas for a specific tier. Returns sessions per week, max duration, device integration count, history retention days, and expert mode availability. Returns an error object if the tier name is unknown. |
| GET    | `/check/feature/{feature}` | ---           | Check whether a feature is accessible at a given tier. Accepts `tier` as a query parameter (default `FREE`). Returns `{"allowed": true}` or `{"allowed": false}`.                                                                      |
| GET    | `/check/path`              | ---           | Check whether an API path is accessible at a given tier. Accepts `path` and `tier` as query parameters. Used by the middleware to gate access to premium endpoints.                                                                    |
| GET    | `/gates`                   | ---           | Retrieve the full frontend gate configuration. Returns a mapping of UI elements to their required tier, used by the Next.js frontend to show/hide features.                                                                          |

### Tier Limits Response

``` json
{
  "tier": "pro",
  "sessions_per_week": 50,
  "max_duration_min": 120,
  "device_integrations": 10,
  "history_days": 365,
  "expert_mode": true
}
```
