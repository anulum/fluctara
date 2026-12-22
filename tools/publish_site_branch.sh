#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publish the built website on the gh-pages branch
#
# Usage: publish_site_branch.sh SITE_DIRECTORY
# The site replaces everything on the branch except manual/, the versioned manual that
# releases add. An unchanged site makes no commit. The push is never forced: when another
# publication came first it is refused, and a new run publishes on top of that one.
set -euo pipefail

readonly BRANCH=gh-pages
stop() {
    echo "publish site: $*" >&2
    exit 1
}

(( $# == 1 )) || { echo "Usage: $0 SITE_DIRECTORY" >&2; exit 2; }
site=$(realpath -e -- "$1")
for file in index.html 404.html CNAME robots.txt .well-known/tdmrep.json; do
    [[ -s $site/$file ]] || stop "$file is missing or empty in $site"
done
[[ ! -e $site/manual ]] || stop "manual/ belongs to the releases, the site must not contain it"

repository=$(git rev-parse --absolute-git-dir)
source=$(git rev-parse HEAD)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export GIT_INDEX_FILE=$scratch/index

parent=()
status=0
git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null || status=$?
case $status in
    0)
        git fetch --quiet --no-tags --depth=1 origin "refs/heads/$BRANCH"
        published=$(git rev-parse FETCH_HEAD)
        parent=(-p "$published")
        ;;
    2) published= ;; # the first publication
    *) stop "cannot read the branches of the remote" ;;
esac

# Build the new tree in a separate index; no working tree is touched.
git -C "$site" --git-dir="$repository" --work-tree="$site" add --all --force .
# Without this file GitHub Pages runs Jekyll, which drops .well-known/.
empty=$(git hash-object -w --stdin </dev/null)
git update-index --add --cacheinfo "100644,$empty,.nojekyll"
if [[ -n $published ]] && git cat-file -e "$published:manual" 2>/dev/null; then
    git read-tree --prefix=manual/ "$published:manual"
fi
tree=$(git write-tree)

if [[ -n $published && $tree == "$(git rev-parse "$published^{tree}")" ]]; then
    echo "unchanged: $BRANCH already holds the site"
    exit 0
fi
commit=$(git commit-tree "$tree" "${parent[@]}" -m "docs(site): publish ${source:0:12}" \
    -m "Built by the site workflow from commit $source." \
    -m "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)")
git push --quiet origin "$commit:refs/heads/$BRANCH"
echo "published $(git ls-tree -r --name-only "$tree" | wc -l) files as ${commit:0:12}"
