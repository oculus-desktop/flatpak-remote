#!/bin/bash
# Run the VLC extension's tree in a Fedora container as Oculus apps will: mounted at /app/extensions/vlc, with no libvlc in /usr
# (the libraries libvlc's plugins link to are installed, as the Platform provides them).
#   smoke-test.sh <tree>        <tree> is what EXT_TREE_OUT=<dir> vlc/build.sh made
# Needs host podman.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree>}")
podman run --rm -v "$tree:/ext:ro,Z" registry.fedoraproject.org/fedora:45 bash -euxc '
dnf -y install vlc-libs vlc-plugins-base vlc-plugin-ffmpeg vlc-plugin-pulseaudio python3 >/dev/null 2>&1
dnf -y remove --noautoremove vlc-libs vlc-plugins-base vlc-plugin-ffmpeg vlc-plugin-pulseaudio >/dev/null 2>&1 || true
rm -rf /usr/lib64/vlc /usr/lib64/libvlc*
mkdir -p /app/extensions && cp -a /ext /app/extensions/vlc
export LD_LIBRARY_PATH=/app/extensions/vlc/lib64
# libvlc starts even with no plugins, so read its own account of the plugins it found
python3 - <<PY 2>&1 | tee /tmp/vlc.log
import ctypes
lib = ctypes.CDLL("libvlc.so.5")
lib.libvlc_new.restype = ctypes.c_void_p
args = (ctypes.c_char_p * 1)(b"--verbose=2")
assert lib.libvlc_new(1, args)
PY
grep "browsing .*/app/extensions/vlc/lib64/vlc/plugins" /tmp/vlc.log
loaded=$(sed -n "s/.*plug-ins loaded: \([0-9]*\) modules.*/\1/p" /tmp/vlc.log)
test "${loaded:-0}" -gt 100
echo SMOKE TEST PASSED
'
