#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lint every tracked Dockerfile
set -euo pipefail

# Losing a required build recipe must not silently shrink the lint set.
git ls-files --error-unmatch -- Dockerfile .devcontainer/Dockerfile >/dev/null
# Dockerfile.dockerignore is a recipe's build-context filter, not a recipe.
git ls-files -z -- ':(glob,icase)**/Dockerfile' ':(glob,icase)**/Dockerfile.*' \
    ':(glob,icase)**/*.dockerfile' ':(exclude,glob,icase)**/*.dockerignore' |
    xargs -0 hadolint --failure-threshold info --
