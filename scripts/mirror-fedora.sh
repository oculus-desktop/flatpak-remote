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
    skopeo copy --retry-times 3 --override-arch amd64 --override-os linux --dest-creds "${GHCR_USER:-oculus-desktop}:$GHCR_TOKEN" "$src" "$dst"
done < "$here/../runtime/mirrored-extensions.txt"
