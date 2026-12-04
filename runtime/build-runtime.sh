#!/bin/bash
# Build com.oculusdesktop.Platform or com.oculusdesktop.Sdk as an OCI Flatpak bundle.
#
# Runs inside a Fedora container (fedora:$FEDORA_RELEASE) with flatpak and dnf available:
#   build-runtime.sh <platform|sdk> <out-dir.oci>
# The tree is the same package set as Fedora's runtime of that kind (base-<kind>-packages.txt, extracted
# from the f$FEDORA_RELEASE runtime image) plus the Oculus packages from the Pantheon repo.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=../config.env
. "$here/../config.env"

kind=${1:?usage: build-runtime.sh <platform|sdk> <out-dir.oci>}
out=${2:?usage: build-runtime.sh <platform|sdk> <out-dir.oci>}
case "$kind" in
    platform) id=com.oculusdesktop.Platform ;;
    sdk) id=com.oculusdesktop.Sdk ;;
    *) echo "unknown runtime kind: $kind" >&2; exit 2 ;;
esac

pantheon_repo=${PANTHEON_REPO:-/repo}
work=$(mktemp -d)
root=$work/root
tree=$work/tree
# A runtime build dir has an (empty) files/ for /app, the runtime itself in usr/, and var/
mkdir -p "$root" "$tree/files" "$tree/usr" "$tree/var/tmp"
ln -sfn ../run "$tree/var/run"
trap 'rm -rf "$work"' EXIT

grep -hv '^\s*#\|^\s*$' "$here/base-$kind-packages.txt" "$here/oculus-$kind-packages.txt" | sort -u > "$work/packages"

dnf -y --installroot="$root" --use-host-config --releasever="$FEDORA_RELEASE" \
    --repofrompath="oculus-pantheon,file://$pantheon_repo" --setopt=oculus-pantheon.gpgcheck=0 \
    --setopt=install_weak_deps=False --setopt=tsflags=nodocs \
    install $(cat "$work/packages")

# A Flatpak runtime's usr/ is the /usr of the installed system, with /etc kept as usr/etc
cp -a "$root/usr/." "$tree/usr/"
mkdir -p "$tree/usr/etc"
cp -a "$root/etc/." "$tree/usr/etc/" 2>/dev/null || true

# flatpak-runtime-config is a Fedora-internal package that isn't in the public repos, so its files are vendored
cp -a "$here/overlay/etc/." "$tree/usr/etc/"
if [ "$kind" = sdk ]; then
    cp -a "$here/overlay-sdk/etc/." "$tree/usr/etc/"
fi
for site in "$tree"/usr/lib/python3*/site-packages; do cp "$here/overlay/sitecustomize.py" "$site/"; done
mkdir -p "$tree/usr/cache/fontconfig"
rm -rf "$tree/usr/share/doc" "$tree/usr/share/man" "$tree/usr/share/info" "$tree/usr/share/locale" \
       "$tree/usr/lib/sysimage/rpm-migrate" "$tree/usr/lib/sysimage/dnf"

sed "s|@VERSION@|$OS_VERSION|g" "$here/metadata.$kind.in" > "$tree/metadata"

# Fail early if the Oculus pieces didn't make it in
test -e "$tree/usr/lib64/libgranite-7.so.7" || { echo "granite is missing from the $kind runtime" >&2; exit 1; }
if [ "$kind" = sdk ]; then
    test -e "$tree/usr/bin/flatpak-builder-lint" -o -e "$tree/usr/bin/meson" || { echo "SDK tools are missing" >&2; exit 1; }
fi

repo=$work/repo
flatpak build-export --runtime --arch="$ARCH" "$repo" "$tree" "$OS_VERSION"
flatpak build-bundle --runtime --oci --arch="$ARCH" "$repo" "$out" "$id" "$OS_VERSION"
echo "built $out"
