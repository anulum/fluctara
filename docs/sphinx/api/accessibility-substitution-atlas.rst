.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Accessibility Substitution Atlas

Accessibility Substitution Atlas
================================

Fluctara can select an accessible presentation alternative only when the user
explicitly requests ``visual``, ``tactile``, or ``text`` through the selective
profile field ``FLD-ACCESS-ALTERNATIVE``. The server-held atlas maps that choice
to versioned recipes for separately packaged and qualified candidates. It never
silently changes modality.

Every atlas and recipe snapshot is content-addressed, review-bounded, and
fail-closed. Compilation rejects unknown, suspended, withdrawn, expired, or
policy-incompatible recipes. Candidate registration also checks source and
target modalities, required target tags, and the exact package safety-policy
digest before storing the binding.

Honest equivalence boundary
---------------------------

A recipe preserves only the target package's declared programme goals. It does
not establish equivalent sensory experience, delivered dose, physiological
effect, tolerability, or outcome. Every selected decision therefore reports
``outcome_equivalence: false`` together with its qualitative sensory load,
unquantified or bounded uncertainty, setup requirements, evidence label,
source references, and a user-facing explanation.

The ``text`` alternative is explicitly non-stimulatory. Actuating visual and
tactile alternatives still require their own current device calibration,
qualification claim, capability route, safety policy, and normal protocol
compilation. A recipe cannot confer those authorities.

Version and custody
-------------------

The packaged v1 snapshot is authenticated by ``atlas_sha256`` and validated by
``schemas/fluctara.accessibility-substitution-atlas.v1.schema.json``. Atlas
content remains server-side for registered candidates; public summaries expose
only recipe identities, never the protocol package.

Contract reference
------------------

.. automodule:: fluctara.personalization.substitution_contracts
   :members:

.. automodule:: fluctara.personalization.substitution_atlas
   :members:

.. automodule:: fluctara.personalization.substitution_selection
   :members:
