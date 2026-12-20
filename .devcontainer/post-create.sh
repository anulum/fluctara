#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Install the locked development environment

set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

python3 -m venv .venv-devcontainer
venv_python=.venv-devcontainer/bin/python

"${venv_python}" -m pip install --require-hashes --only-binary=:all: \
    -r .devcontainer/requirements-build-py3.14.txt
"${venv_python}" -m pip install --require-hashes --no-build-isolation \
    -r requirements/ci/requirements-ci-py3.14.txt -r requirements/ci/requirements-ci-changelog-py3.14.txt \
    -r requirements/ci/requirements-ci-test-rigour-py3.14.txt
"${venv_python}" -m pip install --no-deps --no-build-isolation -e .
"${venv_python}" -m pip check
