#!/bin/bash
# Build com.oculusdesktop.Platform.Vlc: Fedora's libvlc (vlc-libs: libvlc, libvlccore and the plugins). No player.
#
# Fedora installs it under /usr/lib64. libvlc looks for its plugins below the directory libvlccore was loaded from, so nothing is
# patched and no variable is set: an app mounts the extension anywhere (say /app/extensions/vlc) and adds lib64 to the library path
# (add-ld-path). The extension keeps Fedora's layout under one root:
#   lib64/libvlc.so.5, libvlccore.so.9    (declare the extension with add-ld-path: lib64)
#   lib64/vlc/plugins/                    the plugins and plugins.dat, the cache libvlc loads them through
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm and python3 (it installs the packages there, for the plugin cache):
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh vlc <lock-dir>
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
mkdir -p "$tree"/{lib64,share/licenses}
for entry in "$r"/usr/lib64/*; do
    case "$(basename "$entry")" in .build-id|debug) ;; *) cp -a "$entry" "$tree/lib64/" ;; esac
done
for d in "$r"/usr/share/licenses/*; do
    [ -d "$d" ] && cp -a "$d" "$tree/share/licenses/"
done

# plugins.dat is the cache libvlc loads the plugins through (the package does not ship it; Fedora writes it in a scriptlet that does
# not run here, and the extension is read-only at run time). vlc-cache-gen loads every plugin to describe it, so the plugins' own
# libraries must be there: install the packages for them and run the tree's generator against the tree's plugins. The paths it records
# are relative to the plugin directory
dnf -y install --setopt=install_weak_deps=False $(grep -v "^#" "$here/packages.txt") >/dev/null
LD_LIBRARY_PATH="$tree/lib64" "$tree/lib64/vlc/vlc-cache-gen" "$tree/lib64/vlc/plugins"
test -s "$tree/lib64/vlc/plugins/plugins.dat"
if grep -aq "$tree" "$tree/lib64/vlc/plugins/plugins.dat"; then echo "plugins.dat names the build directory" >&2; exit 1; fi

relocate_links "$tree" /usr/lib64 "$tree/lib64"
ldconfig -n "$tree/lib64"
bad=$(find "$tree" -type l -lname '/*')
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
dead=$(find "$tree" -xtype l)
[ -z "$dead" ] || { echo "dead links:" >&2; echo "$dead" >&2; exit 1; }

# Running it needs the Platform's libraries: see vlc/smoke-test.sh
finish_extension "$tree" com.oculusdesktop.Platform.Vlc "$out"
