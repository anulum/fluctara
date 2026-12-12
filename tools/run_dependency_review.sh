#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capture dependency and unused-code review reports

set -euo pipefail

if [[ $# != 2 || ( $1 != python && $1 != rust ) ]]; then
    printf 'Usage: %s {python|rust} OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

mode=$1
mkdir -p -- "$2"
output=$(realpath -- "$2")
reports=$(mktemp -d -- "$output/$mode.XXXXXX")
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
printf 'Review reports in %s\n' "$reports"

capture() {
    local tool=$1 findings_status=$2 stdout=$3 status=0
    shift 3
    "$@" > "$reports/$stdout" 2> "$reports/$tool.stderr" || status=$?
    printf '%s exit status %s\n' "$tool" "$status" | tee -a "$reports/status.txt"
    if (( status != 0 && status != findings_status )); then
        cat "$reports/$tool.stderr" >&2
        return "$status"
    fi
}

if [[ $mode == python ]]; then
    status=0
    # Deptry represents `from . import name` with an empty, local module name.
    capture deptry 1 deptry.stdout deptry src/fluctara --no-ansi --json-output "$reports/deptry.json" \
        --known-first-party '' --known-first-party fluctara --known-first-party fluctara_engine \
        --optional-dependencies-dev-groups dev,docs,e2e,rust,validation \
        && jq -e 'type == "array"' "$reports/deptry.json" >/dev/null || status=$?
    capture vulture 3 vulture.txt vulture src/fluctara --sort-by-size || status=$?
    exit "$status"
fi

cd fluctara-rs
cargo metadata --locked --format-version 1 > /dev/null 2> "$reports/cargo-metadata.stderr" || {
    status=$?
    cat "$reports/cargo-metadata.stderr" >&2
    exit "$status"
}
capture cargo-machete 1 cargo-machete.json cargo machete --with-metadata --skip-target-dir --json
jq -e '.crates | type == "array"' "$reports/cargo-machete.json" >/dev/null
