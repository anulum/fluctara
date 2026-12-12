.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — native documentation documentation

Native documentation contract
=============================

Fluctara keeps API contracts beside the code that implements them: Python
docstrings, Rustdoc comments, and TypeScript JSDoc. Architecture and worked use
belong in the existing :doc:`overview`, :doc:`rust-crates`,
:doc:`../getting-started/quickstart`, and :doc:`../tutorials/binaural-session`
pages instead of being copied into every declaration. Runnable Python examples
also live in the repository ``examples/`` directory.

.. _gate-behavior:

Gate behaviour
--------------

``python tools/native_doc_gate.py --base <commit>`` inspects added lines in
Python and Rust public signatures. A newly added or materially changed public
signature must retain a native docstring/comment. Private Python names and
``pub(crate)`` Rust items are outside this public-contract gate. Embedded
negative controls prove that undocumented public fixtures fail rather than
silently passing.

Rust also runs warning-free workspace Rustdoc and compiled doctests. These
whole-workspace checks catch broken links, invalid markup, and examples even
when a declaration did not change.

Required content
----------------

Useful native documentation states the contract needed at the call site:
units/layout, errors and panics, state mutation, feature/platform behaviour,
compatibility, and safety/scientific limits where relevant. It links here or to
the appropriate architecture/tutorial page for broader context. Documentation
must describe implemented behaviour and may not strengthen evidence or product
claims.

Custody
-------

Generated Rustdoc is an ephemeral local/CI build artifact. The native-doc job
does not upload it, and the public Pages workflow deploys only ``docs/site``.
Publishing generated API documentation therefore requires a separate reviewed
custody decision; passing this gate alone grants no publication authority.
