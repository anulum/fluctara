# Plugin Marketplace

**Module:** `src/fluctara/api/v1/marketplace.py` **Prefix:** `/api/v1/marketplace`

The marketplace API manages developer accounts, plugin publishing and discovery, user installs, reviews, and curated collections. All endpoints are ORM-backed via `ORMPluginStore`.

## Developers

| Method | Path                                 | Request Model        | Description                                                                                                                                                  |
|--------|--------------------------------------|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/developers`                        | `RegisterDevRequest` | Register a new developer account. Links a `user_id` to a marketplace developer profile with a display name and tier.                                         |
| GET    | `/developers`                        | ---                  | List all registered developers. Returns an array of developer objects.                                                                                       |
| GET    | `/developers/{developer_id}`         | ---                  | Retrieve a single developer profile by ID. Returns 404 if the developer does not exist.                                                                      |
| GET    | `/developers/{developer_id}/revenue` | ---                  | Retrieve revenue statistics for a developer. Returns total earnings, install counts, and per-plugin breakdowns. Returns 404 if the developer does not exist. |

## Plugins

| Method | Path                             | Request Model    | Description                                                                                                                                                                   |
|--------|----------------------------------|------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins`                       | `PublishRequest` | Publish a new plugin to the marketplace. Requires a valid `developer_id`. Returns the created plugin object with a generated slug. Returns 404 if the developer is not found. |
| POST   | `/plugins/{plugin_id}/versions`  | `VersionRequest` | Add a new version to an existing plugin. Accepts a semantic version string and optional changelog. Returns 404 if the plugin is not found.                                    |
| GET    | `/plugins/{plugin_id}`           | ---              | Retrieve a plugin by its UUID. Returns 404 if not found.                                                                                                                      |
| GET    | `/plugins/slug/{slug}`           | ---              | Retrieve a plugin by its URL-friendly slug. Returns 404 if not found.                                                                                                         |
| GET    | `/search`                        | ---              | Search plugins by query string. Accepts optional `category`, `pricing`, `sort`, and `limit` query parameters. Default sort is by install count, default limit is 20.          |
| GET    | `/featured`                      | ---              | List featured plugins selected by marketplace curators.                                                                                                                       |
| GET    | `/trending`                      | ---              | List trending plugins ranked by recent install velocity.                                                                                                                      |
| POST   | `/plugins/{plugin_id}/install`   | ---              | Install a plugin for a user. Accepts `user_id` as a query parameter. Returns 400 if the plugin is not found or already installed.                                             |
| POST   | `/plugins/{plugin_id}/uninstall` | ---              | Uninstall a plugin for a user. Accepts `user_id` as a query parameter. Returns 404 if the install record is not found.                                                        |
| GET    | `/installs/{user_id}`            | ---              | List all plugins installed by a specific user.                                                                                                                                |

## Reviews

| Method | Path                           | Request Model   | Description                                                                                                     |
|--------|--------------------------------|-----------------|-----------------------------------------------------------------------------------------------------------------|
| POST   | `/plugins/{plugin_id}/reviews` | `ReviewRequest` | Create a review for a plugin. Rating must be between 1 and 5 inclusive. Returns 404 if the plugin is not found. |
| GET    | `/plugins/{plugin_id}/reviews` | ---             | List reviews for a plugin. Accepts optional `limit` query parameter (default 20).                               |
| POST   | `/reviews/{review_id}/helpful` | ---             | Vote a review as helpful. Increments the helpful counter on the review. Returns 404 if the review is not found. |

## Collections

| Method | Path                           | Request Model       | Description                                                                                                      |
|--------|--------------------------------|---------------------|------------------------------------------------------------------------------------------------------------------|
| POST   | `/collections`                 | `CollectionRequest` | Create a curated plugin collection. Accepts a name, description, list of plugin IDs, and an optional curator ID. |
| GET    | `/collections`                 | ---                 | List all plugin collections.                                                                                     |
| GET    | `/collections/{collection_id}` | ---                 | Retrieve a single collection by ID. Returns 404 if not found.                                                    |

## Request Models

**RegisterDevRequest:**

``` json
{
  "user_id": "usr_abc123",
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
  "user_id": "usr_xyz789",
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
  "plugin_ids": ["plg_aaa", "plg_bbb", "plg_ccc"],
  "curator_id": "usr_curator"
}
```

## Search Query Parameters

| Parameter  | Type | Default    | Description                                                                 |
|------------|------|------------|-----------------------------------------------------------------------------|
| `query`    | str  | `""`       | Free-text search string matched against plugin name, description, and tags. |
| `category` | str  | `null`     | Filter by category. Omit to search all categories.                          |
| `pricing`  | str  | `null`     | Filter by pricing model (`free`, `paid`, `freemium`).                       |
| `sort`     | str  | `installs` | Sort order for results.                                                     |
| `limit`    | int  | `20`       | Maximum number of results to return.                                        |
