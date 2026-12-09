<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Commercial license available -->
<!-- © Concepts 1996–2026 Miroslav Šotek. All rights reserved. -->
<!-- © Code 2020–2026 Miroslav Šotek. All rights reserved. -->
<!-- ORCID: 0009-0009-3560-0851 -->
<!-- Contact: www.anulum.li | protoscience@anulum.li -->
<!-- Fluctara — Tenant-bound service integration contracts -->

# Service integration contracts

This API negotiates a read-only contract for an account-owned tenant. It does
not activate an external connector, transfer customer data, accept a remote
command, qualify a device or confer clinical or commercial eligibility. The
legacy `/api/v1/sdk` (persistent) and `/api/v3/sdk` (in-memory) stores are
compatibility surfaces; their keys do not authenticate this API.

## Identity and key custody

The tenant owner first creates a tenant through the authenticated
`POST /api/v1/tenants/` route. Only that current owner may create, list or
revoke its service keys. These management operations use an account access
token or authenticated cookie with CSRF protection. They never accept a
service key as an account role.

| Method | Path | Result |
| --- | --- | --- |
| `POST` | `/api/v1/integration-contracts/tenants/{tenant_id}/keys` | `201`; one-time `service_key` plus metadata, `Cache-Control: no-store` |
| `GET` | `/api/v1/integration-contracts/tenants/{tenant_id}/keys` | metadata only; `limit` 1–100 and `before` cursor; response includes `next_cursor` |
| `POST` | `/api/v1/integration-contracts/tenants/{tenant_id}/keys/{key_id}/revoke` | idempotent withdrawn metadata |
| `POST` | `/api/v1/integration-contracts/resolve` | negotiated read-only contract, authenticated by `Authorization: ServiceKey ...` |

An issue request contains a label (1–80 characters), `scopes` (currently only
`integration.contract.read`, or an empty list), and `rate_limit_per_minute`
(1–120, default 60). The raw `fls1.*` key is shown only in the `201` response;
store it in a secret manager and transmit it only over HTTPS. The database
stores its random secret's SHA-256 digest, never the raw key. Listing and
revocation never return key material or the digest. Rotation is issue-new,
switch consumer, revoke-old; deleting a tenant or changing its owner makes
previously issued keys unusable. The service resolver checks the current
tenant and revocation state on every request.

To enumerate all keys, call the list route again with `before` set to the
previous response's `next_cursor` until that field is `null`. The cursor is a
key identifier, not a credential, and a cursor from another tenant is
rejected. Newly issued keys appear on a fresh listing.

For a local test account, after creating the tenant, issue a bounded key:

```sh
curl -X POST 'https://api.fluctara.com/api/v1/integration-contracts/tenants/[TENANT_ID]/keys' \
  -H 'Authorization: Bearer [ACCOUNT_ACCESS_TOKEN]' \
  -H 'Content-Type: application/json' \
  -d '{"label":"contract-reader","scopes":["integration.contract.read"],"rate_limit_per_minute":60}'
```

Copy the returned `service_key` to a private secret store. Do not put it in a
URL, public example, console log or analytics event. The examples here use
placeholders, not actual credentials.

## Version and capability negotiation

The service caller presents a key in the header and sends its independent
consumer version set. Provider versions `1` and `2` are supported; the
highest common version is selected. An old consumer advertising only `1`
continues to receive `fluctara.integration-contract.v1`; a newer one
advertising `1` and `2` receives `v2`. Version `2` adds the granted scope and
the current deprecation state. Version `1` remains supported with no
retirement date. An unsupported set produces `406`, not an invented fallback.

```sh
curl -X POST 'https://api.fluctara.com/api/v1/integration-contracts/resolve' \
  -H 'Authorization: ServiceKey [SERVICE_KEY]' \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":"[TENANT_ID]","consumer_versions":["1","2"],"required_capability":"integration.contract.read"}'
```

The response names its `schema`, `negotiated_version`, `provider_versions`,
`tenant_id`, service-key identifier, requested capability, state, allowed
operations, per-minute request limit, ownership, qualification and external
connector state. The only available operation is contract resolution itself.
An unknown requested capability returns `200` with `state: "unavailable"`
and no operations; this is not authorisation to try a legacy stub. This
contract holds tenant-scoped metadata only and is `not_clinically_qualified`.

Service requests receive `401` for absent/invalid/withdrawn credentials,
`404` for a different tenant, `401` when the issuing owner no longer owns it,
`403` for missing scope,
`406` for incompatible versions and `429` when the durable per-key, per-minute
allowance is exhausted. Requests that pass key and scope validation spend
one allowance even when the requested version or capability is unavailable.
The counter is admitted with one conditional database update so independent
processes cannot each grant the same last unit. Rate limits are request-safety
bounds, not a purchased plan or a promise of commercial entitlement.

## Schema changes and deprecation

Consumers must send every version they can parse and must inspect the exact
`schema` returned. Providers may add optional fields within a version only
when old consumers can ignore them; removing/renaming fields or changing
their meaning requires a new version. A deprecation first needs a published
replacement, migration instructions and a recorded retirement date. No
retirement date for `v1` is currently set. Unknown versions fail closed with
`406`; unknown capabilities remain explicitly unavailable. External
connectors require their own later selection, authority and qualification.
