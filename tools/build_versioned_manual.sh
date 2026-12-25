#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build versioned MkDocs artifacts for release review

set -euo pipefail

if [[ ${1:-} == --verify && $# == 1 ]]; then
    preview=$(mktemp -d)
    trap 'rm -rf -- "$preview"' EXIT
    bash "$0" 0.0.0 "$preview/build"
    cmp "$preview/build/site/manual/0.0.0/index.html" "$preview/build/site/manual/latest/index.html"
    grep -F 'latest/' "$preview/build/site/manual/index.html"
    exit
fi

if (( $# < 2 || $# > 3 )) || [[ ! $1 =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Usage: $0 VERSION OUTPUT_DIRECTORY [PREVIOUS_VERSIONS_BUNDLE]" >&2
    exit 2
fi
version=$1
output=$(realpath -m -- "$2")
previous=
if (( $# == 3 )); then
    previous=$(realpath -e -- "$3")
fi
if [[ -e $output || -L $output ]]; then
    echo "Choose a new output directory: $output" >&2
    exit 2
fi

cd "$(git rev-parse --show-toplevel)"
grep -qx 'docs_dir: docs/manual' mkdocs.yml
renderer=docs/manual/assets/mathjax
if [[ ! -s $renderer/tex-svg.js ]]; then
    echo "Run tools/install_manual_assets.sh first: the manual needs its formula renderer" >&2
    exit 2
fi
mkdir -p -- "$(dirname "$output")"
workspace=$(mktemp -d)
staging=$(mktemp -d "$(dirname "$output")/.manual-release.XXXXXXXX")
trap 'rm -rf -- "$workspace" "$staging"' EXIT

git ls-files --cached --others --exclude-standard -z -- \
    mkdocs.yml mkdocs.versioned.yml docs/manual src/fluctara \
    | tar --null --files-from=- -cf - \
    | tar -xf - -C "$workspace"
cp -R -- "$renderer" "$workspace/docs/manual/assets/"

(
    cd "$workspace"
    git -c init.templateDir= init --quiet -b main
    git config --local user.name "Fluctara documentation"
    git config --local user.email "protoscience@anulum.li"
    git commit --quiet --allow-empty -m "Initialise the local manual build"
    branch=docs-versions
    if [[ -n $previous ]]; then
        git fetch --quiet --no-tags "$previous" "refs/heads/$branch:refs/heads/$branch"
    fi

    mike deploy --config-file mkdocs.versioned.yml --branch "$branch" --deploy-prefix manual \
        --alias-type copy --update-aliases --allow-empty "$version" latest
    mike set-default --config-file mkdocs.versioned.yml --branch "$branch" --deploy-prefix manual \
        --allow-empty latest
    mike list --json --config-file mkdocs.versioned.yml --branch "$branch" --deploy-prefix manual

    mkdir "$staging/site"
    git archive "$branch" | tar -xf - -C "$staging/site"
    git bundle create "$staging/manual-versions.bundle" "refs/heads/$branch"
)
test -f "$staging/site/manual/$version/index.html"
test -f "$staging/site/manual/latest/index.html"
test -f "$staging/site/manual/versions.json"
mv -T -n -- "$staging" "$output"
test ! -e "$staging"
