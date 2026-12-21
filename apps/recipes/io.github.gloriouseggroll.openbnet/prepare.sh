#!/bin/bash
# Point the recipe at one upstream commit: write it into the manifest, vendor that commit's crates and name it in the
# metainfo so Oculus Software sees an update. Run by scripts/prepare-app.sh, from this repository, never from upstream's.
#   UPSTREAM_COMMIT=<sha> prepare.sh <checkout of flatpak-remote to edit>
set -euo pipefail
id=io.github.gloriouseggroll.openbnet
here=$(cd "$(dirname "$0")" && pwd)
dir=$1/apps/recipes/$id
commit=${UPSTREAM_COMMIT:-$(sed -n 's/^ *commit: *\([0-9a-f]\{40\}\)$/\1/p' "$dir/$id.yml")}
[[ $commit =~ ^[0-9a-f]{40}$ ]] || { echo "not a commit: $commit" >&2; exit 1; }

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
git init -q "$work"
GIT_ALLOW_PROTOCOL=https GIT_TERMINAL_PROMPT=0 git -C "$work" fetch -q --depth=1 https://github.com/GloriousEggroll/openbnet.git "$commit"
date=$(git -C "$work" log -1 --format=%cs FETCH_HEAD)
version=$(git -C "$work" show FETCH_HEAD:Cargo.toml | sed -n '/^\[workspace.package\]/,/^\[/s/^version *= *"\([0-9A-Za-z.+-]*\)"/\1/p')
git -C "$work" show FETCH_HEAD:Cargo.lock > "$work/Cargo.lock"

# The checkout is of the last commit that touched the recipe: a file it shares with other apps may be newer than that
cp "$here/../../overlays/_shared/multiarch-audit.c" "$1/apps/overlays/_shared/" 2>/dev/null || true
python3 -I "$here/cargo-sources.py" "$work/Cargo.lock" "$dir/cargo-sources.json"
sed -i "s/^\( *commit: *\)[0-9a-f]\{40\}$/\1$commit/" "$dir/$id.yml"
sed -i "s|<release version=\"[^\"]*\" date=\"[^\"]*\"/>|<release version=\"$version+${date//-/}.${commit:0:7}\" date=\"$date\"/>|" \
    "$dir/$id.metainfo.xml"
echo "openbnet $version at ${commit:0:7} ($date)" >&2
