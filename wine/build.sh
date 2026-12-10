#!/bin/bash
# Build com.oculusdesktop.Platform.Wine: Fedora's Wine (WoW64 build, 64- and 32-bit), wine-mono, Gecko, winetricks, cabextract.
#
# Fedora installs Wine under /usr/{bin,lib64,lib,share} and its launchers find the rest relative to their own location,
# so the extension keeps Fedora's layout under one root; an app mounts it at, say, /app/wine:
#   bin/                       wine -> wine64, wineserver -> wineserver64, wine32, wineserver32, wineboot, winecfg,
#                              winetricks, cabextract, unzip ...
#   lib64/wine-wow64/wine/     x86_64-unix, x86_64-windows, i386-windows: 64-bit Wine, and 32-bit programs through WoW64
#   lib/wine-wow64/wine/       i386-unix (the 32-bit Wine loader for `wine32`); its i386-windows is the one in lib64
#   share/wine/                wine.inf, fonts, nls, wine-mono and wine-gecko installers
#   lib64/ lib/                the native libraries that Wine's drivers dlopen and the Platform lacks (libgphoto2, libpcap ...)
# Apps put /app/wine/bin on PATH and /app/wine/lib64 (and /app/wine/lib for 32-bit Wine) in LD_LIBRARY_PATH; the 32-bit
# half of the libraries Wine needs (X11, Mesa, PulseAudio ...) comes from Compat.i386.
#
# Fedora's Windows DLLs carry debugging symbols (1.5 GB, twice); they are stripped, and the 32-bit copy is a link.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm, binutils and python3:
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh wine <lock-dir>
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
r64="$work/root64/usr" r32="$work/root32/usr"
mkdir -p "$tree"/{bin,lib,lib64,share}

# Programs. Fedora's `wine` and `wineserver` are alternatives links made by a scriptlet that does not run here.
for f in wine64 wineserver64 winedump winetricks cabextract unzip unzipsfx funzip zipinfo; do
    [ -e "$r64/bin/$f" ] && cp -a "$r64/bin/$f" "$tree/bin/"
done
for f in wine32 wineserver32; do [ -e "$r32/bin/$f" ] && cp -a "$r32/bin/$f" "$tree/bin/"; done
ln -s wine64 "$tree/bin/wine"
ln -s wineserver64 "$tree/bin/wineserver"
# The tools that are links to `wine` (wineboot, winecfg, regedit, msiexec ...)
for f in "$r64"/bin/*; do
    if [ -L "$f" ] && [ "$(readlink "$f")" = wine ]; then cp -a "$f" "$tree/bin/"; fi
done

# Wine's own files, and the native libraries beside them
cp -a "$r64/lib64/wine-wow64" "$tree/lib64/"
cp -a "$r32/lib/wine-wow64" "$tree/lib/"
cp -a "$r64/share/wine" "$tree/share/"
copy_libs() {   # <from> <to>: the libraries and their directories, not Wine's own tree
    for entry in "$1"/*; do
        case "$(basename "$entry")" in wine-wow64|debug|.build-id) ;; *) cp -a "$entry" "$2/" ;; esac
    done
}
copy_libs "$r64/lib64" "$tree/lib64"
copy_libs "$r32/lib" "$tree/lib"
mkdir -p "$tree/share/licenses"
for d in "$work"/root64/usr/share/licenses/*; do
    case "$(basename "$d")" in wine*|cabextract|winetricks|unzip|mingw*-wine-gecko) cp -a "$d" "$tree/share/licenses/" ;; esac
done

# Both halves carry the same 32-bit Windows DLLs (built twice: they differ in a timestamp and checksum): keep one copy of
# each file the x86_64 package has too. The i686 package also has a few the WoW64 one lacks (services.exe, rpcss.exe ...).
a="$tree/lib64/wine-wow64/wine/i386-windows" b="$tree/lib/wine-wow64/wine/i386-windows"
if [ -d "$b" ]; then
    while IFS= read -r f; do
        if [ -f "$a/$f" ] && [ "$(stat -c %s "$a/$f")" = "$(stat -c %s "$b/$f")" ]; then ln -sfr "$a/$f" "$b/$f"; fi
    done < <(cd "$b" && find . -type f -printf '%P\n')
fi

# Debugging symbols out of the Windows binaries (the builtin DLLs keep their Wine signature)
find "$tree/lib64/wine-wow64" "$tree/lib/wine-wow64" -type f \
    \( -name '*.dll' -o -name '*.exe' -o -name '*.sys' -o -name '*.drv' -o -name '*.ocx' -o -name '*.acm' -o -name '*.ax' \
       -o -name '*.cpl' -o -name '*.vxd' -o -name '*.tlb' -o -name '*.mui' -o -name '*.msstyles' \) \
    -print0 | xargs -0 -r -n 200 -P "$(nproc)" strip --strip-debug 2>/dev/null || true

relocate_links "$tree" /usr/lib64 "$tree/lib64"
ldconfig -n "$tree/lib64" "$tree/lib"
bad=$(find "$tree" -type l -lname '/*')
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
# Every link must lead somewhere (the i386-windows link above, the wine -> wine64 ones)
dead=$(find "$tree" -xtype l)
[ -z "$dead" ] || { echo "dead links:" >&2; echo "$dead" >&2; exit 1; }

# Running it needs the Platform's libraries: see wine/smoke-test.sh
finish_extension "$tree" com.oculusdesktop.Platform.Wine "$out"
