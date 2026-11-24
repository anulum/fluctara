# Plugin Marketplace

**Module:** `src/fluctara/api/v1/marketplace.py` **Prefix:** `/api/v1/marketplace`

The marketplace API manages developer accounts, plugin publishing and discovery, user installs, reviews, and curated collections. All endpoints are ORM-backed via `ORMPluginStore` and require an authenticated bearer token.

## Developers

| Method | Path                                 | Request Model        | Description                                                                                                                                                  |
|--------|--------------------------------------|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/developers`                        | `RegisterDevRequest` | Register a new developer account bound to the authenticated caller's user ID with a display name and tier.                                                   |
| GET    | `/developers`                        | ---                  | List all registered developers (private `user_id` and `total_revenue` fields redacted).                                                                      |
| GET    | `/developers/{developer_id}`         | ---                  | Retrieve a single public developer profile by ID. Returns 404 if the developer does not exist.                                                               |
| GET    | `/developers/{developer_id}/revenue` | ---                  | Retrieve revenue statistics (`total_revenue`, `plugin_count`) for the caller's own developer account. Returns 403 for foreign accounts and 404 if not found. |

## Plugins

| Method | Path                             | Request Model    | Description                                                                                                                                                                        |
|--------|----------------------------------|------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins`                       | `PublishRequest` | Publish a new plugin under the caller's own `developer_id`, recording its initial version and incrementing `plugin_count`. Returns 403 for foreign developers and 404 if absent.   |
| GET    | `/plugins`                       | ---              | List published plugins ordered by descending install count.                                                                                                                        |
| POST   | `/plugins/{plugin_id}/versions`  | `VersionRequest` | Add a new version to a plugin owned by the caller and update its current version. Returns 403 for foreign plugins and 404 if the plugin is not found.                              |
| GET    | `/plugins/{plugin_id}/versions`  | ---              | List all recorded versions of a plugin in chronological order (including the initial published version). Returns 404 if the plugin is not found.                                   |
| GET    | `/plugins/{plugin_id}`           | ---              | Retrieve a plugin by its ID. Returns 404 if not found.                                                                                                                             |
| GET    | `/plugins/slug/{slug}`           | ---              | Retrieve a plugin by its unique URL slug. Returns 404 if not found.                                                                                                                |
| GET    | `/search`                        | ---              | Search plugins by query string, `category`, `pricing`, `sort` (`installs`, `rating`, `newest`), and `limit` (default 20, max 200).                                                 |
| GET    | `/featured`                      | ---              | List up to 10 plugins for the featured catalogue shelf.                                                                                                                            |
| GET    | `/trending`                      | ---              | List up to 10 plugins ranked by descending install count.                                                                                                                          |
| POST   | `/plugins/{plugin_id}/install`   | ---              | Install a plugin for the authenticated caller (one active install per user per plugin; increments `installs`). Returns 400 if the plugin is not found or already installed.        |
| POST   | `/plugins/{plugin_id}/uninstall` | ---              | Uninstall a plugin for the authenticated caller and decrement `installs`. Returns 404 if no active install exists.                                                                 |
| GET    | `/installs`                      | ---              | List all active plugins installed by the authenticated caller.                                                                                                                     |

## Reviews

| Method | Path                           | Request Model   | Description                                                                                                                               |
|--------|--------------------------------|-----------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins/{plugin_id}/reviews` | `ReviewRequest` | Create or update the caller's 1–5 star review (one review per user per plugin) and recompute the plugin's `rating` and `rating_count`. Returns 404 if not found. |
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

**PublishRequest:**

``` json
{
  "developer_id": "dev_abc123",
  "name": "Gamma Boost Protocol",
  "description": "Enhanced gamma entrainment with adaptive feedback",
  "category": "protocols",
  "pricing": "free",
  "price_cents": 0,
  "version": "1.0.0",
  "tags": ["gamma", "entrainment", "cognitive"]
}
```

Supported `category` values: `protocols`, `devices`, `audio`, `visualization`, `analytics`, `other`.

Supported `pricing` values: `free`, `paid`, `freemium`.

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
| `pricing`  | str  | `null`     | Filter by pricing model (`free`, `paid`, `freemium`).                                    |
| `sort`     | str  | `installs` | Sort order for results: `installs` (default), `rating`, or `newest`.                     |
| `limit`    | int  | `20`       | Maximum number of results to return (`1` to `200`).                                      |
