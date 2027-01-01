<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — membership access documentation
-->

# Membership access and navigation

The application groups destinations into Listen, Create & explore, Practice & lab,
and Account. Your purchased library and account controls remain reachable when
membership verification fails or a subscription expires.

Discover and direct workspace routes distinguish available tools, previews, and
experimental lab tools. Unavailable planned capabilities have no launch link and
explain what is missing. An upgrade does not configure a provider, qualify a device,
or activate an unfinished capability.

## Caller projection

`GET /api/v1/membership/access` requires authentication and returns
`Cache-Control: no-store`. Its `membership-access.v1` response contains:

| Field | Meaning |
|---|---|
| `user_id` | Authenticated subject, never selected by query input |
| `tier` | Effective unexpired paid, granted or server-allowlisted tier |
| `listening` | Existing listening policy: seconds, UTC expiry, weekly commercial cap |
| `features` | Existing catalogue identifiers mapped to minimum tier and eligibility |

`GET /api/v1/membership/access/features/{feature}` returns the identical catalogue
entry for one known identifier. An unknown identifier returns 404. Both routes
return 401 without authentication and 503 when membership cannot be verified.
A `tier` query parameter does not change the caller's rights.

Catalogue eligibility is distinct from runtime readiness and execution admission.
This projection adds no new pricing, administrative role or hardware
qualification. The routes of a paid item check the plan themselves; see
[Paid routes](enterprise.md#paid-routes).
The older catalogue checks use the supplied tier, which defaults to `FREE`.
`GET /api/v1/membership/check/feature/{feature}` needs the feature name in the path.
`GET /api/v1/membership/check/path` needs a decoded path in the `path` query
parameter. For the signed-in account’s rights, use `GET /api/v1/membership/access`.

The UI retains membership information only in memory, discards obsolete account/route
responses, and rechecks on navigation, window focus, reconnection, paid expiry and
the versioned projection’s server-provided freshness boundary.
Failure displays unverified membership and offers retry; it never invents Free
membership or persists remembered paid rights as offline authorisation.

## Compatibility and rollback

The new routes are additive. Existing page URLs, the `/profiles` alias, purchase
records and download authorisation remain intact. Deploy the API before the UI;
an older API makes membership unverified while the library and account links remain
usable. Roll back the UI first if needed, then remove the additive API routes.
No database migration or customer-data deletion is required.

## Versioned capability policy

`GET /api/v1/membership/capabilities` returns `capability-projection.v1` for the
current authenticated account. It includes the existing listening policy,
canonical `decisions`, an explicit `catalogue_aliases` map, server `verified_at`
and `refresh_after` timestamps, and `rollout` metadata. Responses are not cached.
The UI refresh deadline is at most sixty seconds and is shortened by membership
expiry or a scheduled activation boundary. Unknown versions, stale replies and
cross-account responses cannot supply displayed eligibility.

`GET /api/v1/membership/capabilities/{capability}` returns one decision. For example,
`device_integration` and `catalogue.device-integration` share the same canonical
result.
Unknown identifiers return `deny` with `unknown_capability`; they never inherit
legacy default-allow behaviour. A known catalogue decision reports
`catalogue_eligible`, `membership_required` or `membership_unavailable`.

Catalogue eligibility does not authorise execution. The separately registered
`listening.stream.start`, `listening.local.start` and `studio.generator.render`
operations retain their existing admission, validation and runtime checks.
`purchase.programme.download` reports `asset_context_required`: membership alone
cannot authorise a purchased file, and a subscription downgrade cannot revoke
an independently acquired asset entitlement.

Only exact POST bindings for stream activation, local listening admission and
the six Studio generators participate in the policy middleware. Other legacy
routes retain their existing owners. The table of
[paid routes](enterprise.md#paid-routes) names complete routes, never prefixes. Responses from mapped operation handlers carry `X-Capability-Policy` and `X-Capability-Id`.
These headers describe the commercial policy, not a safety or delivery receipt.

Set `FLUCTARA_CAPABILITY_POLICY_MODE=current` together with an explicitly
UTC-offset-qualified ISO `FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT` to schedule
`current-rights.v1`. Until that instant the selected version remains
`legacy-rights.v1`. Setting the mode back to `baseline` rolls back selection.
The default is unscheduled baseline. Invalid settings make the new projection
and mapped operations unavailable; they do not disable independent account or
purchase endpoints.

Both versions preserve the same existing economic rules. `rollout.rights_version`
remains `legacy-rights.v1`, including acquired periods and grants. No subscriber,
purchase, checkout or grant rows are rewritten. This metadata does not implement
or approve a future price change, new resource cap, administrative role or clinical
qualification. Deploy the API before the new UI; an older API produces an explicit
unverified membership state. Rollback does not require restoring a database.

::: fluctara.platform.capability_policy

::: fluctara.platform.capability_rollout
