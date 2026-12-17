#!/bin/bash
# Build com.oculusdesktop.Platform.Mono: Fedora's Mono runtime (mono-core with the class libraries Fedora splits out of it).
#
# Fedora installs Mono under /usr/{bin,lib64,lib} and /etc/mono. Mono finds its assemblies and configuration relative to
# libmono-2.0 (<root>/lib/mono, <root>/etc/mono), so the extension keeps Fedora's layout under one root; an app mounts it at,
# say, /app/extensions/mono:
#   bin/       mono, mono-sgen, mcs, csharp, gacutil, ...
#   lib64/     libmono-2.0, libMonoPosixHelper, libgdiplus (declare the extension with add-ld-path: lib64)
#   lib/mono/  the assemblies (4.5-api, gac, ...)
#   etc/mono/  machine.config and the rest
# Apps put <mount>/bin on PATH.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm and python3:
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh mono <lock-dir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
unpack_locks "$work" "$lockdir/lock.json"

tree="$work/tree"
r="$work/root64"
mkdir -p "$tree"/{bin,lib,lib64,etc,share/licenses}

cp -a "$r/usr/bin/." "$tree/bin/"
for entry in "$r"/usr/lib64/*; do
    case "$(basename "$entry")" in .build-id|debug) ;; *) cp -a "$entry" "$tree/lib64/" ;; esac
done
cp -a "$r/usr/lib/mono" "$tree/lib/"
cp -a "$r/etc/mono" "$tree/etc/"
for d in "$r"/usr/share/licenses/*; do
    [ -d "$d" ] && cp -a "$d" "$tree/share/licenses/"
done

# Fedora's wrappers (mcs, csharp, ...) run `exec /usr/bin/mono /usr/lib/mono/...`: they must find Mono beside themselves. The
# interpreter line (#!/usr/bin/sh) is the runtime's and stays
for f in "$tree"/bin/*; do
    if [ -f "$f" ] && [ ! -L "$f" ] && [ "$(head -c2 "$f")" = "#!" ] && tail -n +2 "$f" | grep -q '/usr/'; then
        sed -i -e '1a here=$(cd "$(dirname "$(readlink -f "$0")")" \&\& pwd)' \
               -e '2,$ s#/usr/bin/#$here/#g' -e '2,$ s#/usr/lib/#$here/../lib/#g' -e '2,$ s#/usr/lib64/#$here/../lib64/#g' "$f"
    fi
done
# What is left that names /usr cannot be relocated; there should be none
left=$(for f in "$tree"/bin/*; do
    if [ -f "$f" ] && [ ! -L "$f" ] && [ "$(head -c2 "$f")" = "#!" ] && tail -n +2 "$f" | grep -q '/usr/'; then echo "$f"; fi
done)
[ -z "$left" ] || { echo "programs that still name /usr:" >&2; echo "$left" >&2; exit 1; }

relocate_links "$tree" /usr/lib64 "$tree/lib64"
relocate_links "$tree" /usr/lib "$tree/lib"
relocate_links "$tree" /usr/bin "$tree/bin"
ldconfig -n "$tree/lib64"
bad=$(find "$tree" -type l -lname '/*')
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
dead=$(find "$tree" -xtype l)
[ -z "$dead" ] || { echo "dead links:" >&2; echo "$dead" >&2; exit 1; }

# Running it needs the Platform's libraries: see mono/smoke-test.sh
finish_extension "$tree" com.oculusdesktop.Platform.Mono "$out"
