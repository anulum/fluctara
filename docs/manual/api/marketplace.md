# Plugin Marketplace

**Module:** `src/fluctara/api/v1/marketplace.py` **Prefix:** `/api/v1/marketplace`

The marketplace API manages developer accounts, plugin publishing and discovery, user installs, reviews, and curated collections. All endpoints are ORM-backed via `ORMPluginStore` and require an authenticated bearer token.

The `PluginMarketplace` Python class stores records in memory. The HTTP routes use the database-backed store for persistence and keep one review per account and plugin.

## Developers

| Method | Path | Request Model | Description |
|--------|------|---------------|-------------|
| POST | `/developers` | `RegisterDevRequest` | Register a new developer account bound to the authenticated caller's user ID. The `tier` is a request only: the account starts unverified at the `free` tier and 70 % share, and the request is kept as `requested_tier`. An unknown tier returns 422. |
| GET | `/developers` | --- | List all registered developers (private `user_id`, `total_revenue` and `tier_grants` fields redacted). |
| GET | `/developers/review` | --- | Operators only (403 otherwise). List developers whose tier request, or a tier held from before grants existed, awaits an operator decision. |
| GET | `/developers/{developer_id}` | --- | Retrieve a single public developer profile by ID. Returns 404 if the developer does not exist. |
| POST | `/developers/{developer_id}/tier` | `TierGrantRequest` | Operators only (403 otherwise). Grant a tier, which sets `verified` and `revenue_share_pct`, and append an audit entry to `tier_grants`. Returns 404 for an unknown developer and 422 for an unknown tier. |
| GET | `/developers/{developer_id}/revenue` | --- | Retrieve revenue statistics (`tier`, `revenue_share_pct`, `total_revenue`, `plugin_count`) for the caller's own developer account. Returns 403 for foreign accounts and 404 if not found. |

### Developer tiers

A tier carries the public `verified` mark and the revenue share, so it is granted by an operator and never taken
from the publisher's request.

| Tier | `verified` | `revenue_share_pct` |
|------|------------|---------------------|
| `free` | `false` | 70.0 |
| `verified` | `true` | 80.0 |
| `premium` | `true` | 85.0 |

- **Audit.** Each grant appends one entry to the developer's `tier_grants` with:
  - `tier`, `verified` and `revenue_share_pct`: the new terms;
  - `previous_tier`;
  - `granted_by`: the operator's user id;
  - `granted_at`: UTC, ISO 8601.
- **Privacy.** `tier_grants` appears only in operator responses. The public profile shows the terms but not who
  granted them.
- **Legacy accounts.** Accounts registered before grants existed keep the tier they asked for; they are not
  downgraded. They are listed by `GET /developers/review` until an operator grants a tier.
  - A legacy account has no stored share, so its `revenue_share_pct` reads `null` until that grant.
- **Compat surface.** `POST /api/v3/marketplace/developers` records the request the same way: unverified, base share,
  `requested_tier` kept, and 400 for an unknown tier.
  - The compat surface has no grant route. Its route contract is locked, and it is set to converge onto this
    marketplace.

In `/api/v3/marketplace` each account retains 16 developer profiles
and 16 plugins across its profiles. A plugin keeps its latest 16
versions. Installs, reviews, collections and later additions each have
a separate limit of 16 per writer. The oldest item leaves first. When
a plugin expires, its slug becomes available again and the process
removes it from collections, install lists and reviews. A stored record
over 64 KiB of UTF-8 JSON returns 422, including after a partial edit.

## Plugins

| Method | Path                             | Request Model    | Description                                                                                                                                                                        |
|--------|----------------------------------|------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins`                       | `PublishRequest` | Publish a new plugin under the caller's own `developer_id`, recording its initial version and incrementing `plugin_count`. Returns 403 for foreign developers and 404 if absent.   |
| GET    | `/plugins`                       | ---              | Return up to 20 plugins by descending install count. Use `GET /search` with a larger `limit` for up to 200 results.                                                                                                                        |
| POST   | `/plugins/{plugin_id}/versions`  | `VersionRequest` | Add a new version to a plugin owned by the caller and update its current version. Returns 403 for foreign plugins and 404 if the plugin is not found.                              |
| GET    | `/plugins/{plugin_id}/versions`  | ---              | List all recorded versions of a plugin in chronological order (including the initial published version). Returns 404 if the plugin is not found.                                   |
| GET    | `/plugins/{plugin_id}`           | ---              | Retrieve a plugin by its ID. Returns 404 if not found.                                                                                                                             |
| GET    | `/plugins/slug/{slug}`           | ---              | Retrieve a plugin by its unique URL slug. Returns 404 if not found.                                                                                                                |
| GET    | `/search`                        | ---              | Search plugins by query string, `category`, `pricing`, `sort` (`installs`, `rating`, `newest`), and `limit` (default 20, max 200).                                                 |
| GET    | `/featured`                      | ---              | Return the 10 most recently published plugins, or all plugins if fewer exist.                                                                                                                            |
| GET    | `/trending`                      | ---              | List up to 10 plugins ranked by descending install count.                                                                                                                          |
| POST   | `/plugins/{plugin_id}/install`   | ---              | Install a plugin for the authenticated caller (one active install per user per plugin; increments `installs`). Returns 400 if the plugin is not found or already installed.        |
| POST   | `/plugins/{plugin_id}/uninstall` | ---              | Uninstall a plugin for the authenticated caller and decrement `installs`. Returns 404 if no active install exists.                                                                 |
| GET    | `/installs`                      | ---              | List all active plugins installed by the authenticated caller.                                                                                                                     |

## Reviews

| Method | Path                           | Request Model   | Description                                                                                                                               |
|--------|--------------------------------|-----------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins/{plugin_id}/reviews` | `ReviewRequest` | Create or update the caller's 1–5 star review (one review per user per plugin) and recompute `rating` and `rating_count`. Edits retain the review ID and helpful votes. Returns 404 if not found. |
| GET    | `/plugins/{plugin_id}/reviews` | ---             | List newest reviews for a plugin. Accepts optional `limit` query parameter (default 20, max 200).                                         |
| POST   | `/reviews/{review_id}/helpful` | ---             | Vote a review as helpful (one vote per user per review; repeat votes return `{"voted": false}`). Returns 404 if the review is not found.  |

## Collections

| Method | Path                           | Request Model       | Description                                                                                                         |
|--------|--------------------------------|---------------------|---------------------------------------------------------------------------------------------------------------------|
| POST   | `/collections`                 | `CollectionRequest` | Create a curated plugin collection bound to the authenticated caller as `curator_id`.                               |
| GET    | `/collections`                 | ---                 | List all plugin collections.                                                                                        |
| GET    | `/collections/{collection_id}` | ---                 | Retrieve a single collection by ID. Returns 404 if not found.                                                       |

## Request Models

**RegisterDevRequest:**

``` json
{
  "display_name": "Jane Developer",
  "tier": "free"
}
```

**TierGrantRequest** (operators only):

``` json
{
  "tier": "verified"
}
```

**PublishRequest:**

``` json
{
  "developer_id": "dev_abc123",
  "name": "Gamma Boost Protocol",
  "description": "Enhanced gamma entrainment with adaptive feedback",
  "category": "audio",
  "pricing": "free",
  "price_cents": 0,
  "version": "1.0.0",
  "tags": ["gamma", "entrainment", "cognitive"]
}
```

Standard category labels are `audio`, `biofeedback`, `clinical`, `visualization`, `analytics`, `integration`, `theme`, and `other`.

Standard pricing labels are `free`, `one_time`, `subscription`, and `freemium`. The HTTP API stores category and pricing as strings. Search filters match the stored labels exactly.

**VersionRequest:**

``` json
{
  "version": "1.1.0",
  "changelog": "Added adaptive threshold support"
}
```

**ReviewRequest:**

``` json
{
  "rating": 5,
  "title": "Excellent protocol",
  "body": "Noticeable improvement in focus after two weeks."
}
```

`rating` must be an integer from 1 to 5 inclusive.

**CollectionRequest:**

``` json
{
  "name": "Focus Essentials",
  "description": "Top-rated plugins for cognitive enhancement",
  "plugin_ids": ["plg_aaa", "plg_bbb", "plg_ccc"]
}
```

## Search Query Parameters

| Parameter  | Type | Default    | Description                                                                              |
|------------|------|------------|------------------------------------------------------------------------------------------|
| `query`    | str  | `""`       | Free-text search string matched against plugin name, description, slug, and tags.        |
| `category` | str  | `null`     | Filter by category. Omit to search all categories.                                       |
| `pricing`  | str  | `null`     | Filter by the exact stored pricing label.                                    |
| `sort`     | str  | `installs` | Use `rating` to rank by score and then review count, or `newest` for publication order. All other values rank by install count.                     |
| `limit`    | int  | `20`       | Maximum number of results to return (`1` to `200`).                                      |
