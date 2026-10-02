SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Finding workspace user guide

Finding Workspace
=================

Open **Evidence findings** from Create & explore or Discover and sign in. This
experimental workspace records descriptive observations and their sources. A
finding does not establish efficacy, diagnose a condition or independently
validate an interpretation. Urgent review is a recorded priority; it does not
send an alert or perform emergency adjudication.

Select Actual Source Evidence
-----------------------------

A finding requires an existing graph owned by your account. Choose that graph
and a present or withdrawn source object. Missing objects are unavailable. The
form derives the subject pseudonym and exact source versions and digests from
the server, and checks them again when you save. If no graph exists, the workspace
says so; it does not create or fabricate source evidence. The evidence inspector
is read-only. You may look up an exact owned graph ID when the bounded list is
unavailable. A failed read and a verified empty list remain different states.

Record and Correct
------------------

Select the finding kind, observation basis, review priority and occurrence time
in UTC. Enter structured direction, reason, completeness and adherence; optional
units, categories, endpoint relevance and versioned links remain your declarations.
Do not enter direct identifiers, contact details, raw samples or clinical narratives.
Null results require a null direction, non-adherence requires non-adherent state,
and contradictory replication requires an existing finding to contradict.

Saving creates an immutable revision. A correction needs a changed observation,
a correction reason and the exact current revision and digest. The original source
cannot be replaced silently. If its graph has advanced, the existing service can
refuse a correction. Reload after a conflict. No write is retried automatically.
An interrupted write may already be stored; reload before changing it. An explicit
retry of unchanged create content retains its key while the same editor stays open.

History, Terminal Actions and Export
------------------------------------

Open a finding to request its complete chronological history or its actual server
integrity receipt. The receipt is the server's verification result; the browser
does not independently verify its signatures. Withdrawal and rights pseudonymisation
require an explicit reason and confirmation. They append terminal revisions and
retain the complete earlier history. Pseudonymising the current subject is not
erasure of older subject references, including those in the full JSON export.
Terminal findings cannot be corrected again. Download requests are explicit and
save the authenticated full history as JSON.

Read Proposals and Aggregates
-----------------------------

An optional exact claim filter limits review proposals. Proposed holds and reviews
have no mutation authority: they do not promote a claim or change notifications,
safety policy or devices. Aggregates describe active/corrected findings, including
multiple findings for one subject. Fractions count findings, not person prevalence
or treatment efficacy. The configured threshold and complementary suppression
hide small groups. Hidden counts and versions remain absent, never synthetic zeros.
Reads have a 15-second deadline and an 8 MiB body limit; use explicit reload after
network, authentication, integrity or resource refusals. Signing out or changing
account lineage discards all private workspace state. Interface controls are
available in English and Slovak; source identifiers remain literal.

Custom ID Addressability
------------------------

The app refuses new custom IDs containing ``/``, URL dot segments ``.`` or
``..``, or reserved names ``aggregate`` and ``impact-summary``. Empty IDs use
the server-generated identity. Older colliding IDs remain a limitation of the
existing single-segment API; a failed read is never replaced with another record.
