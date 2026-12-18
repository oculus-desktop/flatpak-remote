#!/bin/bash
# Install the RPMs of org.tigervnc.vncviewer.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
#
# Only what the viewer is built and run with: FLTK's headers and the two libraries it links to, and PAM's headers for
# TigerVNC's configure step. The manifest's cleanup removes /include and /lib/libpam* from the finished app.
set -euo pipefail
# Where the app is installed; only a test of this script sets it
APP=${APP:-/app}

# Run as root (as CI does), bsdtar restores each file's owner and mode, and fails on setgid files when it cannot set the group.
# Neither belongs in /app: files are owned by whoever builds, and setuid or setgid bits are dropped
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm; do
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done

find root -perm /6000 -exec chmod ug-s {} +

mkdir -p "$APP/include" "$APP/lib" "$APP/share/licenses"
cp -a root/usr/include/FL root/usr/include/security "$APP/include/"
cp -a root/usr/lib64/libfltk.so* root/usr/lib64/libfltk_images.so* "$APP/lib/"
cp -a root/usr/share/licenses/fltk1.3 "$APP/share/licenses/"
# pam-devel's link points at a library beside it; the library itself is the Platform's
ln -sf /usr/lib64/libpam.so.0 "$APP/lib/libpam.so"
