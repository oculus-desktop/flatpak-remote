#!/bin/bash
# Mirror the Fedora-owned runtime extensions that our runtime still references (GL drivers, locale,
# codecs) into our registry, so a system with only the Oculus remote can install them.
# Extension IDs stay org.fedoraproject.* because the runtime metadata names them.
#   mirror-fedora.sh                (uses runtime/mirrored-extensions.txt)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

: "${GHCR_TOKEN:?set GHCR_TOKEN}"
while read -r name; do
    [ -z "$name" ] && continue
    case "$name" in \#*) continue ;; esac
    src="docker://registry.fedoraproject.org/f$FEDORA_RELEASE/$name:latest"
    dst="docker://$REGISTRY_HOST/$REGISTRY_NS/fedora-f$FEDORA_RELEASE-$name:latest"
    # Only the architecture we build for: copying every image of the manifest list uploads in parallel, and ghcr denied
    # the later uploads while it was still creating the package
    work=$(mktemp -d)
    skopeo copy --retry-times 3 --override-arch amd64 --override-os linux "$src" "oci:$work/src:latest"
    # An extension with extra data runs apply_extra in the runtime it names; make that our runtime (retarget-extension.py)
    if python3 "$here/retarget-extension.py" "$work/src" "$work/out" "$OS_VERSION" >/dev/null; then from="$work/out"
    else [ $? = 3 ] || exit 1; from="$work/src"; fi
    skopeo copy --retry-times 3 --dest-creds "${GHCR_USER:-oculus-desktop}:$GHCR_TOKEN" "oci:$from:latest" "$dst"
    rm -rf "$work"
done < "$here/../runtime/mirrored-extensions.txt"
