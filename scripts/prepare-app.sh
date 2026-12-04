#!/bin/bash
# Fetch an app's source, apply downstream patches and retarget its manifest at the Oculus runtime.
#   prepare-app.sh <app-id> <repo owner/name> <manifest path or "auto"> <commit> <out-dir>
# Writes oculus-manifest.json next to the app's own manifest (so relative paths still work) and its path, relative to
# <out-dir>, to <out-dir>/.oculus-manifest-path.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

id=$1 repo=$2 manifest=$3 ref=$4 out=$5

git clone --quiet "https://github.com/$repo.git" "$out"
git -C "$out" checkout --quiet "$ref"
git -C "$out" submodule update --init --recursive --quiet || true

# Downstream patches for an app live in apps/patches/<id>/*.patch
if compgen -G "$here/../apps/patches/$id/*.patch" >/dev/null; then
    for p in "$here/../apps/patches/$id/"*.patch; do
        git -C "$out" apply "$p"
    done
fi

if [ "$manifest" = auto ]; then
    manifest=$(cd "$out" && find . -maxdepth 3 \( -name "$id.json" -o -name "$id.yml" -o -name "$id.yaml" \) | head -1 | sed 's|^\./||')
    [ -n "$manifest" ] || { echo "no manifest for $id in $repo" >&2; exit 1; }
fi

# Next to the original manifest: its relative paths (sources, included modules) are relative to its own directory
dest="$(dirname "$manifest")/oculus-manifest.json"
rc=0
python3 "$here/retarget-manifest.py" "$out/$manifest" "$out/$dest" "$OS_VERSION" "$id" || rc=$?
[ "$rc" -eq 0 ] || exit "$rc"
echo "$dest" > "$out/.oculus-manifest-path"
