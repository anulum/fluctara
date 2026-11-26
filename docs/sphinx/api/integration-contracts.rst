.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Tenant-bound service integration contracts

Service integration contracts
=============================

``POST /api/v1/integration-contracts/resolve`` negotiates a read-only
contract for an account-owned tenant. It does not activate an external
connector, expose customer data or a remote command, qualify a device, or
confer clinical or commercial eligibility. The legacy ``/api/v1/sdk``
(persistent) and ``/api/v3/sdk`` (in-memory) keys do not authenticate this API.

An authenticated tenant owner creates keys at
``POST /api/v1/integration-contracts/tenants/{tenant_id}/keys``. The response
shows the raw ``fls1.*`` key exactly once and sets ``Cache-Control: no-store``.
Only a SHA-256 digest of its independently random 256-bit secret is stored.
``GET`` on the same path lists metadata only; ``POST`` to
``/tenants/{tenant_id}/keys/{key_id}/revoke`` persistently withdraws it.
Management requires an account access token or cookie with CSRF protection;
service keys cannot act as account roles. A changed owner or deleted tenant
also makes an older key unusable.

An issue request accepts ``label`` (1–80 characters), ``scopes`` (currently
only ``integration.contract.read`` or empty), and ``rate_limit_per_minute``
(1–120; default 60). Store the returned key privately and send it only over
HTTPS in ``Authorization: ServiceKey [SERVICE_KEY]``. Never place a key in a
URL or log. The resolver checks tenant, revocation and scope on every call.

Consumers send ``tenant_id``, ``consumer_versions`` and
``required_capability``. A consumer advertising ``["1"]`` receives schema
``fluctara.integration-contract.v1``; one advertising ``["1", "2"]`` receives
``v2``. Version 2 adds scope and deprecation state. Both provider versions
remain supported, with no v1 retirement date. No common version returns
``406``. The response exposes contract metadata and only its own resolve
operation. An unknown capability is ``unavailable`` with no operations;
external connectors are unavailable and the contract is not clinically
qualified.

Absent/invalid/withdrawn key returns ``401``; wrong or no-longer-owned tenant
``404``; missing scope ``403``; incompatible version ``406``; exhausted
durable per-key minute allowance ``429``. A validated request spends one
allowance even when its version or capability is unavailable. One conditional
database update admits the allowance across service processes. These bounds
are not price, medical eligibility or product subscription entitlements.

For migration, clients advertise every schema they can parse and verify the
returned ``schema``. Optional additive fields may appear within a version;
renaming or changing a field's meaning requires a new version. Retirement of
v1 would require an announced replacement, migration instructions and a
recorded date. No such date is set. The separate product manual's
``api/integration-contracts.md`` contains the route table and
placeholder-only HTTP example.
