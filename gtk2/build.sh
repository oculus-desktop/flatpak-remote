#!/bin/bash
# Build com.oculusdesktop.Platform.Gtk2: Fedora's GTK 2, for the prebuilt Electron apps and proprietary launchers that apps such
# as Lutris start. Nothing the Platform has (GTK 3 and 4, cairo, pango, gdk-pixbuf ...) is repeated.
#
# Fedora installs it under /usr/lib64 and /usr/share; GTK looks for its modules below a path baked in at build time, which
# GTK_PATH overrides. An app mounts the extension at /app/extensions/gtk2 (the input method cache names that path) and sets
#   GTK_PATH=/app/extensions/gtk2/lib64/gtk-2.0
#   GTK_IM_MODULE_FILE=/app/extensions/gtk2/lib64/gtk-2.0/2.10.0/immodules.cache
# The extension keeps Fedora's layout under one root:
#   lib64/libgtk-x11-2.0.so.0, libgdk-x11-2.0.so.0, libgailutil.so.18   (declare the extension with add-ld-path: lib64)
#   lib64/gtk-2.0/                   engines, input method modules, print backends, a11y modules
#   lib64/gtk-2.0/2.10.0/immodules.cache   the input methods (ibus), for GTK_IM_MODULE_FILE
#   share/themes/                    GTK 2 themes (Raleigh; Fedora 45 has no Adwaita one)
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm and python3:
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh gtk2 <lock-dir>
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
for dir in themes gtk-2.0; do
    if [ -d "$r/usr/share/$dir" ]; then cp -a "$r/usr/share/$dir" "$tree/share/"; fi
done
for d in "$r"/usr/share/licenses/*; do
    [ -d "$d" ] && cp -a "$d" "$tree/share/licenses/"
done
# GTK 2 reads input methods from a cache file (immodules.cache) that lists absolute module paths: Fedora's is written by a
# scriptlet that does not run here, and would name /usr. Write one for the mount point apps are told to use (the README); apps
# point GTK_IM_MODULE_FILE at it. Only ibus-gtk2 ships a loadable module; GTK 2 has "simple" and "xim" built in.
mount=/app/extensions/gtk2
immodules="$tree/lib64/gtk-2.0/2.10.0/immodules"
cache="$tree/lib64/gtk-2.0/2.10.0/immodules.cache"
{
    echo "# GTK+ Input Method Modules file, for $mount"
    if [ -f "$immodules/im-ibus.so" ]; then
        echo
        echo "\"$mount/lib64/gtk-2.0/2.10.0/immodules/im-ibus.so\""
        echo '"ibus" "IBus (Intelligent Input Bus)" "ibus" "/usr/share/locale" "ja:ko:zh:*"'
    fi
} > "$cache"

relocate_links "$tree" /usr/lib64 "$tree/lib64"
ldconfig -n "$tree/lib64"
bad=$(find "$tree" -type l -lname '/*')
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
dead=$(find "$tree" -xtype l)
[ -z "$dead" ] || { echo "dead links:" >&2; echo "$dead" >&2; exit 1; }

# Running it needs the Platform's libraries: see gtk2/smoke-test.sh
finish_extension "$tree" com.oculusdesktop.Platform.Gtk2 "$out"
