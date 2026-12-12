#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compare independently built release distributions
set -euo pipefail
export LC_ALL=C

if [[ $# != 2 ]]; then
  echo "Usage: bash $0 INPUT_DIRECTORY OUTPUT_DIRECTORY" >&2
  exit 2
fi
inputs=$(realpath -- "$1")
output=$(realpath -m -- "$2")
cd "$(dirname "$0")/.."
commit=$(git rev-parse HEAD)
if [[ -n ${GITHUB_SHA:-} && "$commit" != "$GITHUB_SHA" ]]; then
  echo "The checked-out commit differs from the workflow commit." >&2
  exit 1
fi
app=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
engine=$(python -c 'import tomllib; print(tomllib.load(open("fluctara-rs/Cargo.toml", "rb"))["workspace"]["package"]["version"])')
test -n "$app" && test -n "$engine" || exit 1
if [[ ${GITHUB_REF_TYPE:-} = tag && ${GITHUB_REF_NAME:-} != "v$app" ]]; then
  echo "The release tag must match the application version v$app." >&2
  exit 1
fi

shopt -s dotglob nullglob
artifacts=()
for target in source-distributions native-x86_64 native-aarch64; do
  if [[ $target = source-distributions ]]; then
    expected=("fluctara-$app-py3-none-any.whl" "fluctara-$app.tar.gz" "fluctara_python-$engine.tar.gz")
  else
    expected=()
    for abi in cp311-cp311 cp312-cp312 cp313-cp313 cp314-cp314 cp314-cp314t cp315-cp315; do
      expected+=("fluctara_python-$engine-$abi-manylinux_2_39_${target#native-}.whl")
    done
  fi
  first="$inputs/fluctara-$target/dist"
  second="$inputs/fluctara-rebuild-$target/dist"
  for directory in "$first" "$second"; do
    test "$(head -n 1 "$directory/../checks/environment.txt")" = "$commit"
    (
      cd "$directory"
      files=(*)
      test "${#files[@]}" -eq "$((${#expected[@]} + 1))"
      for file in "${files[@]}"; do
        test -f "$file" && test -s "$file" && test ! -L "$file" || exit 1
      done
      # Recompute only the expected names. Never follow paths from a downloaded list.
      sha256sum -- "${expected[@]}" | cmp - SHA256SUMS
    )
  done
  for name in "${expected[@]}"; do
    test ! "$first/$name" -ef "$second/$name"
    cmp -- "$first/$name" "$second/$name"
    artifacts+=("$first/$name")
    echo "Independent rebuild matched $name"
  done
done

mkdir -- "$output"
cp -- "${artifacts[@]}" "$output/"
cd "$output"
sha256sum -- *.whl *.tar.gz > SHA256SUMS
sha256sum --strict --check SHA256SUMS
