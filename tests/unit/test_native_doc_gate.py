# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native-documentation gate tests
"""Executable negative and positive controls for the native-documentation gate."""

from tools.native_doc_gate import python_findings, run_self_test, rust_findings


def test_embedded_negative_controls() -> None:
    """The deliberate broken fixtures must be rejected in every CI run."""

    run_self_test()


def test_private_python_and_crate_visible_rust_are_outside_public_contract() -> None:
    """Internal declarations do not create false-positive public API failures."""

    assert not python_findings("def _internal() -> None:\n    pass\n", {1})
    assert not rust_findings("pub(crate) fn internal() {}\n", {1})


def test_signature_change_uses_existing_native_documentation() -> None:
    """Changing a documented signature is allowed without rewriting its docs."""

    python_source = (
        'def exposed(value: int) -> int:\n    """Return the value."""\n    return value\n'
    )
    rust_source = "/// Return the value.\npub fn exposed(value: i32) -> i32 { value }\n"
    assert not python_findings(python_source, {1})
    assert not rust_findings(rust_source, {2})
