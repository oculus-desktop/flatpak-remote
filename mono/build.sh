#!/bin/bash
# Build com.oculusdesktop.Platform.Mono: Fedora's Mono (mono-core, mono-devel and what they need), 64- and 32-bit.
#
# Tree (an app mounts the extension at, say, /app/mono):
#   bin/            the 64-bit tools (mono, mcs, csc ... ); mono32 and mono-sgen32 are the 32-bit runtime
#   lib64/          64-bit native libraries (libmonosgen, libgdiplus, ...)
#   lib/            the managed assemblies (lib/mono/4.5, the GAC), which both sizes share, and the 32-bit native libraries
#   etc/mono/       Mono's configuration
# Mono finds lib/ and etc/ relative to the directory of its executable, so nothing needs configuring but the library path:
# LD_LIBRARY_PATH=/app/mono/lib64 for `mono`, /app/mono/lib for `mono32`.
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
unpack_locks "$work" "$lockdir/lock.json" "$lockdir/lock-i386.json"

tree="$work/tree"
r64="$work/root64" r32="$work/root32"
mkdir -p "$tree"/{bin,lib,lib64,etc,share}
copy_libs() {   # <from usr/lib dir> <to>
    for entry in "$1"/* "$1"/.[!.]*; do
        [ -e "$entry" ] || [ -L "$entry" ] || continue
        case "$(basename "$entry")" in
            .build-id|build-id|debug|systemd|udev|tmpfiles.d|sysusers.d|rpm|mono-source-libs) ;;
            *) cp -a "$entry" "$2/" ;;
        esac
    done
}
cp -a "$r64"/usr/bin/. "$tree/bin/"
copy_libs "$r64/usr/lib64" "$tree/lib64"
copy_libs "$r64/usr/lib" "$tree/lib"
copy_libs "$r32/usr/lib" "$tree/lib"      # the same assemblies again, plus the 32-bit native libraries
cp -a "$r64/etc/mono" "$tree/etc/"
cp -a "$r64/usr/share/." "$tree/share/"
[ -d "$r64/usr/include" ] && cp -a "$r64/usr/include" "$tree/include"
# The 32-bit runtime has the same file names as the 64-bit one (multilib); only the executables differ
for f in mono mono-sgen; do
    if [ -x "$r32/usr/bin/$f" ] && [ "$(readelf -h "$r32/usr/bin/$f" | awk '/Class:/{print $2}')" = ELF32 ]; then
        install -m 755 "$r32/usr/bin/$f" "$tree/bin/${f}32"
    fi
done

relocate_links "$tree" /usr/lib "$tree/lib"      # (none expected; a link left absolute fails the check below)
ldconfig -n "$tree/lib64" "$tree/lib"

# Smoke test: the runtime starts, both sizes
LD_LIBRARY_PATH="$tree/lib64" "$tree/bin/mono" --version | head -1
# (the 32-bit one only where the container has a 32-bit loader; the build container does not)
if [ -x "$tree/bin/mono32" ] && [ -e /lib/ld-linux.so.2 ]; then LD_LIBRARY_PATH="$tree/lib" "$tree/bin/mono32" --version | head -1; fi
LD_LIBRARY_PATH="$tree/lib64" "$tree/bin/mono" "$tree/lib/mono/4.5/mcs.exe" --version | head -1
bad=$(find "$tree" -type l -lname '/*')
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }

finish_extension "$tree" com.oculusdesktop.Platform.Mono "$out"
