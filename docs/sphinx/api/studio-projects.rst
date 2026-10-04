Saved Studio projects
=====================

These authenticated endpoints retain generator settings, carrier timelines and immutable revisions.
They do not render audio or grant access to referenced sources. See
:doc:`../userguide/studio` for editing, recovery and operator rollback.

HTTP operations
---------------

All paths below are relative to ``/api/v1/studio/projects``.

* ``POST /`` creates a project from ``content`` and ``idempotency_key``.
* ``GET /`` lists current heads with ``limit`` and an optional ``before`` cursor.
* ``POST /import`` creates a project from a verified ``portable`` envelope.
* ``GET /{project_id}`` reads the current head, or the requested ``revision``.
* ``PUT /{project_id}`` appends content with ``expected_revision`` and an operation key.
* ``GET /{project_id}/export?revision=N`` exports exactly revision N.
* ``DELETE /{project_id}`` compares ``expected_revision`` before erasing all payloads.

The collection endpoint has no trailing slash. Creation and import return 201,
including exact replays; other successful operations return 200. Missing or
foreign content returns 404, a stale head or changed operation identity returns
409, invalid input returns 422, and disabled writes or unavailable encrypted
storage return 503. Authentication failures are handled before project access.

A list cursor is exclusive and scoped to the authenticated owner. Its immutable
creation time and project ID remain usable after that root is deleted. Pagination
is not a snapshot: refresh to discover newly created projects. Request keys are
scoped to the account; reuse the same key and payload after an uncertain response.

Native Python endpoint reference
--------------------------------

.. automodule:: fluctara.api.v1.studio_projects
   :members: create_project, import_project, list_projects, read_project, revise_project, export_project, delete_project

Portable contracts
------------------

.. automodule:: fluctara.contracts.studio_project
   :members: StudioSettings, StudioProjectContent, PortableStudioProject, CreateStudioProject, ReviseStudioProject, DeleteStudioProject, ImportStudioProject, studio_content_json, portable_studio_document

Version-two timeline contracts
------------------------------

``content.schema_version`` discriminates generator v1 from timeline v2. A
matching portable envelope is required on import. The original omitted-version
v1 create/envelope defaults remain supported; explicit unknown versions fail.
Timeline fields are ``title``, ``sample_rate_hz``, ``master_volume``, ``loop``,
``scenes`` and ``markers``. No ambient or visual source fields are admitted.
Scene bodies use the existing carrier vocabulary; no second renderer is added.

.. automodule:: fluctara.contracts.studio_timeline
   :members: VolumePoint, TimelineScene, TimelineMarker, StudioTimelineContent, PortableStudioTimeline, timeline_content_json
