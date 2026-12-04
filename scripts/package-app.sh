#!/bin/bash
# Turn flatpak-builder's repo into an OCI bundle, skipping paid apps.
#   package-app.sh <repo dir> <app-id> <out.oci>
# Exit 3 = the app is paid (Oculus can't sell it) and was skipped.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"
repo=$1 id=$2 out=$3

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
ostree --repo="$repo" checkout --subpath=/files/share "app/$id/$ARCH/stable" "$tmp/share" 2>/dev/null || true
if grep -rqsE 'x-appcenter-stripe|x-appcenter-suggested-price' "$tmp/share/metainfo" "$tmp/share/appdata" 2>/dev/null; then
    echo "$id is a paid app, skipping" >&2
    exit 3
fi

flatpak build-bundle --oci --arch="$ARCH" "$repo" "$out" "$id" stable
echo "built $out"
