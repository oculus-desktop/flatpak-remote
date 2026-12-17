#!/bin/bash
# Run the GTK 2 extension's tree in a Fedora container as Oculus apps will: mounted at /app/extensions/gtk2, with no GTK 2 in /usr.
#   smoke-test.sh <tree>        <tree> is what EXT_TREE_OUT=<dir> gtk2/build.sh made
# Needs host podman. It starts a private X server (Xvfb) inside the container, never the host's display.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree>}")
podman run --rm -v "$tree:/ext:ro,Z" registry.fedoraproject.org/fedora:45 bash -euxc '
dnf -y install gtk2 python3 xorg-x11-server-Xvfb >/dev/null 2>&1
dnf -y remove --noautoremove gtk2 >/dev/null 2>&1 || true
rm -rf /usr/lib64/libgtk-x11-2.0* /usr/lib64/libgdk-x11-2.0* /usr/lib64/libgailutil.so* /usr/lib64/gtk-2.0
mkdir -p /app/extensions && cp -a /ext /app/extensions/gtk2
export LD_LIBRARY_PATH=/app/extensions/gtk2/lib64 GTK_PATH=/app/extensions/gtk2/lib64/gtk-2.0 DISPLAY=:9
(Xvfb :9 >/dev/null 2>&1 &)
sleep 2
python3 - <<PY
import ctypes
gtk = ctypes.CDLL("libgtk-x11-2.0.so.0")
gtk.gtk_init_check.restype = ctypes.c_int
assert gtk.gtk_init_check(None, None), "gtk_init_check failed"
print("GTK", gtk.gtk_check_version(2, 24, 0) or "2.24 or newer")
PY
echo SMOKE TEST PASSED
'
