# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared byte limit tests
"""Request admission and the experience contract use one limit, read from a leaf module."""

from __future__ import annotations

import json
import subprocess
import sys

from fluctara import size_limits
from fluctara.contracts import experience_bundle
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.server import create_app
from fluctara.studio import experience_archive


def test_experience_limit_is_258_mebibytes() -> None:
    assert size_limits.MAX_EXPERIENCE_BYTES == 258 * 1024 * 1024


def test_contract_and_archive_reader_use_the_shared_limit() -> None:
    for module in (experience_bundle, experience_archive):
        assert vars(module)["MAX_EXPERIENCE_BYTES"] is size_limits.MAX_EXPERIENCE_BYTES


def test_server_streams_experience_imports_up_to_the_shared_limit() -> None:
    app = create_app()
    validators = [m for m in app.user_middleware if vars(m)["cls"] is InputValidatorMiddleware]
    assert len(validators) == 1
    streamed = validators[0].kwargs["streamed_zip_paths"]
    import_path = "/api/v1/studio/experience-bundles/import"
    assert streamed == {import_path: size_limits.MAX_EXPERIENCE_BYTES}
    ordinary_limit = validators[0].kwargs["max_body_bytes"]
    assert isinstance(ordinary_limit, int)
    assert ordinary_limit < size_limits.MAX_EXPERIENCE_BYTES


def test_limit_module_imports_nothing_else_from_the_package() -> None:
    script = (
        "import sys, json; import fluctara.size_limits; "
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('fluctara'))))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=300, check=False
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["fluctara", "fluctara.size_limits"]
