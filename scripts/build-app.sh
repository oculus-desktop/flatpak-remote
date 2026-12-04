#!/bin/bash
# Build one app against com.oculusdesktop.Platform and write an OCI bundle.
#   build-app.sh <app-id> <repo owner/name> <manifest path> <tag-or-sha> <out-dir.oci>
# Needs flatpak-builder, and the Oculus remote (with the runtime) configured as "oculus".
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

id=$1 repo=$2 manifest=$3 ref=$4 out=$5
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

git clone --quiet "https://github.com/$repo.git" "$work/src"
git -C "$work/src" checkout --quiet "$ref"

# Downstream patches for an app live in apps/patches/<id>/*.patch
if compgen -G "$here/../apps/patches/$id/*.patch" >/dev/null; then
    for p in "$here/../apps/patches/$id/"*.patch; do
        git -C "$work/src" apply "$p"
    done
fi

python3 "$here/retarget-manifest.py" "$work/src/$manifest" "$work/src/oculus-manifest.json" "$OS_VERSION"

(cd "$work/src" && flatpak-builder --force-clean --disable-rofiles-fuse \
    --install-deps-from=oculus --default-branch=stable \
    --repo="$work/repo" "$work/build" oculus-manifest.json)

flatpak build-bundle --oci --arch="$ARCH" "$work/repo" "$out" "$id" stable
echo "built $out"
