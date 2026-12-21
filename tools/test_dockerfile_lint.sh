#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check Dockerfile discovery and informational findings
set -euo pipefail

gate="$PWD/tools/lint_dockerfiles.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR
git init -q
mkdir -p .devcontainer 'build images'
recipes=(Dockerfile .devcontainer/Dockerfile 'build images/Dockerfile.test' 'build images/worker.dockerfile')
for recipe in "${recipes[@]}"; do
    printf 'FROM alpine:3.20\n' > "$recipe"
done
git add -- "${recipes[@]}"
bash "$gate"

# A recipe's own ignore file is not a recipe, whatever its patterns are.
printf '*\n!src/\n' > 'build images/Dockerfile.test.dockerignore'
printf '*\n' > .devcontainer/Dockerfile.dockerignore
git add -- 'build images/Dockerfile.test.dockerignore' .devcontainer/Dockerfile.dockerignore
bash "$gate"

# An informational finding in any one recipe must fail the entire gate.
for recipe in "${recipes[@]}"; do
    printf 'RUN echo first\nRUN echo second\n' >> "$recipe"
    if bash "$gate" >report 2>&1; then
        echo "Hadolint accepted consecutive RUN instructions in $recipe" >&2
        exit 1
    fi
    grep -F -- "$recipe:3 DL3059" report
    git restore --worktree -- "$recipe"
done

printf "INVALID instruction\n" > .devcontainer/Dockerfile
if bash "$gate" >report 2>&1; then
    echo "Lint accepted an invalid Dockerfile instruction" >&2
    exit 1
fi
grep -Fq ".devcontainer/Dockerfile:1:1" report
git restore --worktree -- .devcontainer/Dockerfile

git rm -q --cached .devcontainer/Dockerfile
if bash "$gate" >report 2>&1; then
    echo 'Lint passed without the tracked development Dockerfile' >&2
    exit 1
fi
grep -Fq '.devcontainer/Dockerfile' report
