<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — An ops artefact path held by a dangling link is refused before any work
-->

# Fixed (2026-12-18 — an ops artefact path held by a dangling link is refused before any work)

- Every `fluctara ops` command that writes an evidence artefact checks the artefact path,
  and its temporary file, before it starts. That check used `Path.exists()`, which reports
  a symbolic link to a missing target as absent. A migration, rollback, drill, probe,
  re-seal or partner-key run therefore did all of its work and was refused only at the end,
  when the final hard link could not replace the link. The check now counts any link as
  existing, so the command stops before the work with the same "refusing to overwrite
  evidence artefact" message and leaves the link alone.
