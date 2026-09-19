# Workspace references

The authenticated `/api/v1/workspace-references` API resolves exact existing
records. It adds no persistence, renderer, commercial entitlement or execution
permission. Original domain APIs retain ownership, encryption, revision conflicts,
resource limits, deletion and lifecycle authority.

## Reference contract

`fluctara.workspace-reference.v1` is a closed object with required fields
`schema_version`, `kind`, `authority`, `id`, `version` and `sha256`. Unknown fields,
schemas and authorities are refused. `sha256` is 64 lowercase hexadecimal
characters. Identifiers are bounded to 128 characters. Numeric revisions are
canonical positive decimal strings, bounded to JavaScript's maximum safe integer;
`01`, floating point, Unicode numerals and `latest` are not aliases.

| Authority | Kind | Exact version | Digest content |
|---|---|---|---|
| `soundscape` | `source` | Catalogue version string | Immutable source recipe metadata described below |
| `cosmic-lab` | `project` | Original revision number as a string | Existing encrypted Lab snapshot's `content_sha256` |
| `session-history` | `render` | `1` | Original retained compilation's `ir_sha256` |

A `render` reference identifies compiled IR, **not an audio download or proof of
physical delivery**. History annotations have their own revisions and do not
change that immutable original compile identity. Saved Audio Studio projects
are not a supported authority in this version; COSMIC Lab retains its own
exploratory project semantics.

Soundscape hashing uses UTF-8 JSON with sorted keys, compact separators and ASCII
escaping. Exactly these native catalogue fields are converted to strings before
encoding: `source_id`, `version`, `kind`, `source_class`, `generator_algorithm`,
`seed`, `approved_use_window_seconds`, `loop_strategy`. Seed conversion happens
on the server, preserving integer precision. Lifecycle, titles and supersession
pointers are excluded. This hash identifies the source recipe, not rendered PCM,
a file's bytes or the entire mutable catalogue response.

## Discovery and resolution

`GET /{authority}/{id}?version={exact_version}` discovers the original digest and
metadata. It never follows the latest project revision or source supersession.
Private lookups perform the existing owner check before disclosing metadata;
foreign and missing identities both return the same 404. Discovery may describe
an inactive source for an inspector.

`POST /resolve` takes the complete pinned reference. It repeats the live ownership
lookup and compares the retained content digest. It returns 409 for a mismatch,
410 for an inactive source, 404 for a missing, deleted or foreign record and 422
for an unsupported contract. No caller-supplied tier or owner field is accepted.
Successful resolution never implies permission to execute or distribute content.

The response schema is `fluctara.workspace-inspection.v1`. It contains `reference`,
`lifecycle`, `artifact`, `duration_ns` and `execution_authorised: false`. Domain
kind, artifact, time and lifecycle combinations must agree. `duration_ns` is a
positive decimal string, preserving nanosecond precision beyond JavaScript's
integer range. For a source it is the approved use window; for original IR it is
the original compiled duration; a project returns null. No sample rate is inferred
for an unrendered source or project. Consumer hardware capability and qualification
remain separate checks.

The TypeScript client validates the complete response and the exact requested
identity. A substituted digest, version or inactive success response cannot
replace the caller's pin. It uses the existing authenticated transport for cookie
rotation, CSRF, request timeout and cancellation. It holds no membership or
cross-account reference cache.

## Compatibility and rollback

No database schema or stored payload changes. Existing Lab revisions, history
snapshots, native codecs and migrations remain authoritative. Deploying the new
router adds reference discovery and resolution. Returning to the previous router
composition makes those routes unavailable while existing domain readers and
writers continue using their established formats. Re-enabling the resolver reads
retained historical revisions without rewriting them, including projects edited
through the older application after rollback.

New clients must treat unavailable reference routes as unavailable; they must not
invent a latest version or turn a reference into an execution request. Do not
roll back by replacing customer databases with an older copy. Existing domain
schema downgrade commands remain operator migration tools, not a prerequisite
for disabling this read-only API.

::: fluctara.contracts.workspace_reference

::: fluctara.workspaces.references
