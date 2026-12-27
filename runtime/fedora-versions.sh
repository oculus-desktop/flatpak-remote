#!/bin/bash
# List the Fedora packages, at their latest versions, that the runtimes are built from beyond Fedora's images:
# the extra packages with their dependencies, and every update to a package the images already have. The pipeline
# hashes this list, so a new version of any of them rebuilds the runtimes (scripts/check-upstream.py).
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with skopeo and python3:
#   fedora-versions.sh > fedora-rpms.txt
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

packages() { grep -hv '^\s*#\|^\s*$' "$@" | tr -d '!' | sort -u; }
# Not Cisco's repository, which the build doesn't use (make-delta.sh)
query() { dnf -q repoquery --disablerepo=fedora-cisco-openh264 --releasever="$FEDORA_RELEASE" --latest-limit=1 --queryformat '%{name}-%{evr}.%{arch}\n' "$@"; }

{
    extra=$(packages "$here"/oculus-*-fedora-packages.txt)
    query --arch=x86_64 --arch=noarch $extra
    query --arch=x86_64 --arch=noarch --recursive --providers-of=requires $extra
    query --arch=i686 $(packages "$here"/oculus-*-i686-packages.txt)
    for base in flatpak-runtime flatpak-sdk; do
        mkdir -p "$work/$base"
        skopeo copy "docker://registry.fedoraproject.org/f$FEDORA_RELEASE/$base:latest" "oci:$work/$base/oci:latest" >&2
        "$here/unpack-base.sh" "$work/$base/oci" "$work/$base"
        query --use-host-config --installroot="$work/$base/root" --upgrades
    done
} > "$work/list"
sort -u "$work/list"
