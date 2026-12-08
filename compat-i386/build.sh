#!/bin/bash
# Build com.oculusdesktop.Platform.Compat.i386, the 32-bit userspace for Oculus apps, from Fedora's i686 RPMs.
#
# It is mounted at /app/lib/i386-linux-gnu by apps that declare it (as freedesktop's Compat.i386 is); the runtime's
# /usr/lib links (runtime/i386-links.txt) lead there. So the tree is Fedora's /usr/lib, plus the Vulkan manifests.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm, binutils, glib2 and python3:
#   build.sh <lock.json> <out-dir.oci>
# Also writes <out-dir.oci>.sonames, the libraries it provides, for the check on apps' 32-bit binaries.
# <lock.json> is from: resolve-rpm-bundle.py resolve compat-i386/packages.txt --arch i686
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
. "$root/config.env"
lock=${1:?usage: build.sh <lock.json> <out-dir.oci>}
out=${2:?usage: build.sh <lock.json> <out-dir.oci>}
prefix=/app/lib/i386-linux-gnu

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
cp "$lock" "$work/lock.json"
python3 "$root/scripts/resolve-rpm-bundle.py" fetch "$work/lock.json" "$work/rpms"
mkdir -p "$work/root"
for f in "$work"/rpms/*.rpm; do rpm2cpio "$f" | (cd "$work/root" && cpio -idm --quiet); done

u="$work/root/usr"
# Some packages still list files under /lib (libgcc), which on a real system is the same directory as /usr/lib
if [ -d "$work/root/lib" ]; then cp -a "$work/root/lib/." "$u/lib/"; fi
tree="$work/tree"
mkdir -p "$tree"
# System configuration directories in /usr/lib mean nothing inside an extension
for entry in "$u"/lib/* "$u"/lib/.[!.]*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    case "$(basename "$entry")" in
        .build-id|build-id|debug|systemd|udev|tmpfiles.d|sysusers.d|sysctl.d|binfmt.d|modprobe.d|rpm|environment.d) ;;
        *) cp -a "$entry" "$tree/" ;;
    esac
done
# Mount points of the extensions that apps put inside this one
mkdir -p "$tree/GL" "$tree/openh264" "$tree/codecs-extra"

# Vulkan finds drivers by manifest; Fedora's name the library by its /usr path
mkdir -p "$tree/share/vulkan/icd.d"
for f in "$u"/share/vulkan/icd.d/*.json; do
    sed -E "s#\"/usr/lib/([^\"]+)\"#\"$prefix/\1\"#" "$f" > "$tree/share/vulkan/icd.d/$(basename "$f")"
done

# Links that point into /usr/lib must point into the extension instead
while IFS= read -r link; do
    target=$(readlink "$link")
    case "$target" in
        /usr/lib/*) ln -sfn "$prefix/${target#/usr/lib/}" "$link" ;;
    esac
done < <(find "$tree" -type l)

# Scriptlets don't run here: generate the module cache they would have
# (the 32-bit tool from the packages, run with their own loader: a 64-bit one can't open these modules)
if [ -d "$tree/gio/modules" ]; then
    "$u/lib/ld-linux.so.2" --library-path "$u/lib" "$u/bin/gio-querymodules-32" "$tree/gio/modules"
fi

# Soname links that Fedora leaves to ldconfig
ldconfig -n "$tree"

# Every library that something in the extension links to must be in it
python3 "$root/scripts/check-elf-deps.py" --elf32 "$tree"

find "$tree" -name '*.so*' -printf '%f\n' | LC_ALL=C sort -u > "$out.sonames"

python3 "$root/nvidia-gl/make-extension.py" "$tree" com.oculusdesktop.Platform.Compat.i386 "$OS_VERSION" "$out"
echo "built com.oculusdesktop.Platform.Compat.i386 ($(du -sh "$tree" | cut -f1) installed)"
