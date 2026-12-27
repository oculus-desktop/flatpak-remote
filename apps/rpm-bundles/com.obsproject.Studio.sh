#!/bin/bash
# Install the RPMs of com.obsproject.Studio.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
#
# Libraries, headers and what a build finds them with go under /app; the manifest's cleanup removes what only the build needs.
# Keep in step with org.videolan.VLC.sh.
set -euo pipefail
# Where the app is installed; only a test of this script sets it
APP=${APP:-/app}

# Run as root (as CI does), bsdtar restores each file's owner and mode, and fails on setgid files when it cannot set the group.
# Neither belongs in /app: files are owned by whoever builds, and setuid or setgid bits are dropped
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done
find root -perm /6000 -exec chmod ug-s {} +

mkdir -p "$APP/bin" "$APP/include" "$APP/lib" "$APP/share"
[ ! -d root/usr/include ] || cp -a root/usr/include/. "$APP/include/"
[ ! -d root/usr/lib64 ] || cp -a root/usr/lib64/. "$APP/lib/"
[ ! -d root/usr/bin ] || cp -a root/usr/bin/. "$APP/bin/"
for dir in licenses pkgconfig cmake aclocal swig ECM ffnvcodec; do
    [ ! -d "root/usr/share/$dir" ] || cp -a "root/usr/share/$dir" "$APP/share/"
done

# A -devel package's link to a library the Platform holds would point at nothing
for link in "$APP"/lib/*.so; do
    if [ -L "$link" ] && [ ! -e "$link" ]; then
        ln -sfn "/usr/lib64/$(readlink "$link")" "$link"
    fi
done

# pkg-config files name /usr
for pc in "$APP"/lib/pkgconfig/*.pc "$APP"/share/pkgconfig/*.pc; do
    [ -e "$pc" ] || continue
    sed -i -e "s#=/usr\$#=$APP#" -e "s#=/usr/#=$APP/#g" -e "s#-I/usr/include#-I$APP/include#g" \
        -e "s#-L/usr/lib64#-L$APP/lib#g" "$pc"
done

# CMake files name /usr too. Only paths to what is now in /app move: the rest is the Platform's
moved=$(mktemp)
for lib in "$APP"/lib/*.so*; do
    [ -e "$lib" ] || continue
    printf 's#/usr/lib64/%s\\([";>)]\\)#%s/lib/%s\\1#g\n' "${lib##*/}" "$APP" "${lib##*/}" >> "$moved"
done
if [ -s "$moved" ] && [ -d "$APP/lib/cmake" ]; then
    find "$APP/lib/cmake" -name '*.cmake' -exec sed -i -f "$moved" {} +
fi
# Those that find themselves from where they are look in lib64, which is lib here
if [ -d "$APP/lib/cmake" ]; then
    find "$APP/lib/cmake" -name '*.cmake' -exec sed -i -e 's#\(_IMPORT_PREFIX}\|PACKAGE_PREFIX_DIR}\)/lib64\([/";]\)#\1/lib\2#g' {} +
fi

# SWIG looks for its library in /usr: a name without the version for SWIG_LIB
for dir in "$APP"/share/swig/[0-9]*; do
    [ -d "$dir" ] && ln -sfn "$(basename "$dir")" "$APP/share/swig/lib"
done
true
