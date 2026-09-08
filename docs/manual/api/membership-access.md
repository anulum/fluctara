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
This projection adds no new pricing, administrative role, paid restriction or
hardware qualification. Existing execution endpoints retain their own checks.
The older `/check/feature` and `/check/path` endpoints compare supplied catalogue
tiers; they are not authenticated-caller entitlement projections.

The UI retains this response only in memory, discards obsolete account/route
responses, and rechecks on navigation, window focus, reconnection and paid expiry.
Failure displays unverified membership and offers retry; it never invents Free
membership or persists remembered paid rights as offline authorization.

## Compatibility and rollback

The new routes are additive. Existing page URLs, the `/profiles` alias, purchase
records and download authorization remain intact. Deploy the API before the UI;
an older API makes membership unverified while the library and account links remain
usable. Roll back the UI first if needed, then remove the additive API routes.
No database migration or customer-data deletion is required.
