# COSMIC Experimental Lab

The Experimental Lab is an authenticated, owner-only workspace for preserving a bounded question, exact source custody, a versioned dataset, an explicit sonification mapping and user annotations. Every artefact is labelled `exploratory_not_validated`. A Lab record is not validated research, a product, an efficacy claim, a publication, or evidence of physical or biological influence.

## Custody and limits

The service keeps a stable owner-scoped exploration identity and appends an encrypted immutable snapshot for each optimistic revision. It never rewrites a prior version. Every lookup includes the authenticated owner, so a foreign identifier is indistinguishable from an absent identifier.

The Lab accepts at most 64 data points and 480,000 render frames, below the general sonification compiler ceiling. Text, annotations, identifiers, sources, dimensions and mappings retain their strict contract bounds. Undeclared fields are rejected. The write surface has no programme, product, visibility, publication, efficacy or claim-state field. The embedded sonification request keeps the compiler's timestamp rule: a `compiled_at` without a UTC offset, or outside the representable UTC range, is refused with `422`.

Deletion removes the root and every encrypted revision. A value-free tombstone retains only the owner/request binding, final digest, revision count and deletion time so an exact retry can be acknowledged without retaining a hypothesis, dataset, mapping or annotation.

## API

All routes require authentication:

- `POST /api/v1/cosmic/lab/explorations` creates an idempotent private record;
- `GET /api/v1/cosmic/lab/explorations` lists only the caller's records;
- `GET /api/v1/cosmic/lab/explorations/{id}` returns the current revision;
- `PUT /api/v1/cosmic/lab/explorations/{id}?expected_revision=N` appends a replacement revision;
- `GET /api/v1/cosmic/lab/explorations/{id}/audition` compiles the exact current revision into a no-autoplay audition package;
- `GET /api/v1/cosmic/lab/explorations/{id}/bundle` exports all retained revisions plus the current deterministic audition; and
- `DELETE /api/v1/cosmic/lab/explorations/{id}` erases private content under optimistic revision control.

There is deliberately no public-token, gallery, community, commerce, programme, claim-promotion or automatic-review endpoint. Public sharing requires separate moderation and legal authority. Any public statement must instead begin as a separate evidence-review record in the accountable claim lifecycle; the Lab record itself cannot be promoted.

## Python API

::: fluctara.cosmic.lab_contracts

::: fluctara.cosmic.lab_store

::: fluctara.cosmic.lab_bundle
