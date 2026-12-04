#!/bin/bash
# Regenerate base-platform-packages.txt from Fedora's published Platform runtime image.
#   extract-base-packages.sh [platform|sdk]
# Run this when FEDORA_RELEASE changes, then review the diff.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

kind=${1:-platform}
case "$kind" in
    platform) image=registry.fedoraproject.org/f$FEDORA_RELEASE/flatpak-runtime ;;
    sdk) image=registry.fedoraproject.org/f$FEDORA_RELEASE/flatpak-sdk ;;
    *) echo "usage: $0 [platform|sdk]" >&2; exit 2 ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
podman pull -q "$image:latest" >/dev/null
cid=$(podman create "$image:latest" /bin/true)
podman export "$cid" | tar -x -C "$work" --wildcards 'files/lib/sysimage/rpm/*'
podman rm "$cid" >/dev/null

podman run --rm -v "$work/files:/root-files:ro,Z" "registry.fedoraproject.org/fedora:$FEDORA_RELEASE" \
    rpm -qa --dbpath /root-files/lib/sysimage/rpm --qf '%{NAME}\n' | sort -u > "$here/base-$kind-packages.txt"
wc -l "$here/base-$kind-packages.txt"
