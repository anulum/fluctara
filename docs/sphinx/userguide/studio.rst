Audio Studio projects
=====================

Creating or changing saved projects requires Studio writes to be enabled on the server. Existing saved projects remain readable when writes are disabled, provided their storage and encryption key are available. They store generator settings and source references, not generated audio files. Raw generator output and mixed programmes are separate workflows.

Save and reopen
---------------

Open Audio Studio, choose Saved projects, then New project. Name the project and choose its generator and parameters. Settings are checked against the server catalogue before saving. Save project writes immediately; edits also autosave after a short pause. Wait for Saved and its revision number before leaving. Unsaved drafts and Undo history live only in the current page; reloading or closing it can lose them.

Open an existing project from the library. Refresh projects reloads the list; Load more projects retrieves older entries. While a project is opening, importing or duplicating, its editing fields and Undo are temporarily locked. A failed operation restores editing with the existing draft retained. Duplicate project copies the committed revision into a separate project. Renaming or editing the copy does not change the original. Undo edit restores a prior draft, not a deleted project or an older server revision.

Failures and account changes
----------------------------

A conflict means another tab changed the saved head. Your draft remains visible; Reload saved project asks before discarding unsaved edits. Export is available only for a committed, currently saved revision. If the network fails, Retry save reuses the original uncertain operation; newer draft edits remain separate. Offline does not mean the draft is backed up locally.

Changing accounts clears private in-memory project state. A late response from the former account must not repopulate the new account workspace. If generator settings cannot load, keep the draft and use Retry settings before saving.

Portable files and audition
---------------------------

Export project downloads a versioned JSON document containing canonical content_json and its SHA-256. Import validates that exact content text and creates a new project owned by the signed-in account; a file does not convey ownership, source rights or rendering admission. Unknown schema versions and corrupt hashes are rejected. Keep exported files private if their settings or source references are sensitive.

Generate saved revision uses the committed settings. Draft edits cannot relabel previously generated audio. Playback requires an explicit Play action. Source references retain their authority, identifier, version and digest; Check sources again refreshes availability without replacing references. Linked-source audition is currently unavailable. A source marked available is metadata evidence, not permission to play or export it.

Delete and recovery
-------------------

Delete project asks for confirmation and removes the project and saved content from normal reads. There is no project Undelete action. Server deletion erases stored revision payloads and retains non-content replay tombstones; it is not proof of physical disk, WAL or backup erasure. Maintain backups and retention procedures separately.

Operator configuration
----------------------

The Studio migration c0d1e2f3a4b5 creates project roots and encrypted revision rows in the application ORM database. Deploy through the existing migration procedure after validating backups and database compatibility. Set FLUCTARA_STUDIO_WRITES_ENABLED=true only with configured FLUCTARA_PHI_ENCRYPTION_KEY and the intended application database. The default is false. Do not rotate or discard encryption keys without a qualified data migration.

For application rollback, disable Studio writes while retaining the schema and encryption key so previous revisions remain readable. Write blocking also prevents deletion. Schema downgrade is always refused, including when the tables are empty, so an already admitted write cannot lose its schema during rollback. Do not bypass this guard to force rollback. Independent-process revision conflict and exact-retry behavior are locally qualified on SQLite and PostgreSQL 16.14. Verify migration, backup and deployment compatibility for the actual target environment separately.

The authenticated API is /api/v1/studio/projects: create/list, import, and project read/revise/delete/export. Writes carry caller-generated idempotency keys; revisions and deletion compare the expected head. Ownership comes from authentication, never a supplied owner field. Export pins a revision. List uses an owner-scoped creation-order cursor; edits do not move the pagination boundary. A newly created project appears on refresh. Saving settings does not authorize a render.
