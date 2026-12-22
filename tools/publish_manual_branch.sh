#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publish a release of the manual below manual/ on gh-pages
#
# Usage: publish_manual_branch.sh previous BUNDLE
#        publish_manual_branch.sh publish SITE_DIRECTORY VERSION
# "previous" writes the versions already published as a bundle for build_versioned_manual.sh
# and writes nothing before the first release. "publish" puts SITE_DIRECTORY/manual on the
# branch and leaves the website as it is. A published version is final: it is never built
# again, and a build that would change or lose an older one is refused. The push is never
# forced, so a run that another publication overtook is refused and can be repeated.
set -euo pipefail

readonly BRANCH=gh-pages
stop() {
    echo "publish manual: $*" >&2
    exit 1
}
usage() {
    echo "Usage: $0 previous BUNDLE | publish SITE_DIRECTORY VERSION" >&2
    exit 2
}

repository=$(git rev-parse --absolute-git-dir)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
fetch_branch() {
    git fetch --quiet --no-tags --depth=1 origin "refs/heads/$BRANCH" ||
        stop "cannot read $BRANCH of the remote; the website is published first"
    published=$(git rev-parse FETCH_HEAD)
}

case ${1:-} in
    previous)
        (( $# == 2 )) || usage
        bundle=$(realpath -m -- "$2")
        fetch_branch
        if ! git cat-file -e "$published:manual" 2>/dev/null; then
            echo "no version of the manual is published yet"
            exit 0
        fi
        # One commit with manual/ alone; the bundle needs a branch, so a scratch repository has it.
        tree=$(printf '040000 tree %s\tmanual\n' "$(git rev-parse "$published:manual")" | git mktree)
        commit=$(git -c user.name="Fluctara documentation" -c user.email=protoscience@anulum.li \
            commit-tree "$tree" -m "Published versions of the manual")
        git init --quiet --bare "$scratch/versions.git"
        git push --quiet "$scratch/versions.git" "$commit:refs/heads/docs-versions"
        git --git-dir="$scratch/versions.git" bundle create --quiet "$bundle" refs/heads/docs-versions
        echo "wrote the published versions to $bundle"
        ;;
    publish)
        (( $# == 3 )) || usage
        site=$(realpath -e -- "$2")
        version=$3
        for file in index.html versions.json latest/index.html "$version/index.html"; do
            [[ -s $site/manual/$file ]] || stop "manual/$file is missing or empty in $site"
        done
        fetch_branch
        if git cat-file -e "$published:manual/$version" 2>/dev/null; then
            echo "unchanged: version $version is already published"
            exit 0
        fi

        # Build the new tree in a separate index; no working tree is touched.
        export GIT_INDEX_FILE=$scratch/index
        git read-tree "$published"
        git rm -r --cached --quiet --ignore-unmatch -- manual
        git -C "$site" --git-dir="$repository" --work-tree="$site" add --force manual
        tree=$(git write-tree)
        if git cat-file -e "$published:manual" 2>/dev/null; then
            while read -r older; do
                [[ $older == latest ]] && continue
                [[ $(git rev-parse --verify --quiet "$tree:manual/$older") == \
                    "$(git rev-parse "$published:manual/$older")" ]] ||
                    stop "the published version $older would change or disappear"
            done < <(git ls-tree -d --name-only "$published:manual")
        fi
        commit=$(git commit-tree "$tree" -p "$published" -m "docs(manual): publish $version" \
            -m "Built by the manual workflow from commit $(git rev-parse HEAD)." \
            -m "Authored by Anulum Fortis & Arcane Sapience (protoscience@anulum.li)")
        git push --quiet origin "$commit:refs/heads/$BRANCH"
        echo "published version $version as ${commit:0:12}"
        ;;
    *) usage ;;
esac
