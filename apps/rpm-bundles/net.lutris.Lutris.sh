#!/bin/bash
# Install the RPMs of net.lutris.Lutris.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
# Same layout as the Steam bundle: 64-bit libraries go to /app/lib, 32-bit ones to /app/lib32, and paths under /usr are
# rewritten to match. Keep in step with com.valvesoftware.Steam.sh.
set -euo pipefail

# Run as root (as CI does), bsdtar restores each file's owner and mode, and fails on setgid files such as lockdev (pulled in by
# libgphoto2) when it cannot set the group. Neither belongs in /app: files are owned by whoever builds, and setuid or setgid
# bits are dropped
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p x86_64 i686
for arch in x86_64 i686; do
    for rpm in *."$arch".rpm; do
        [ -e "$rpm" ] || continue
        bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C "$arch"
    done
done
for rpm in *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C x86_64
done

find x86_64 i686 -perm /6000 -exec chmod ug-s {} +

mkdir -p /app/bin /app/lib /app/lib32 /app/share/vulkan/implicit_layer.d

# 32-bit first: where both architectures ship a file of the same name, the 64-bit one is kept
for entry in i686/usr/lib/*; do
    case "$(basename "$entry")" in
        .build-id|systemd|sysusers.d|tmpfiles.d|udev) ;;
        *) cp -a "$entry" /app/lib32/ ;;
    esac
done
for entry in x86_64/usr/lib64/*; do cp -a "$entry" /app/lib/; done
cp -a x86_64/usr/bin/. /app/bin/
# Python modules: /app/lib/python-site (PYTHONPATH) leads to /app/lib/python3.X/site-packages. The compiled modules are in lib64 (copied
# above), the pure-Python ones (noarch) in lib
for dir in x86_64/usr/lib/python3*; do
    [ -d "$dir" ] || continue
    mkdir -p "/app/lib/$(basename "$dir")"
    cp -a "$dir"/. "/app/lib/$(basename "$dir")/"
done
# The soundfont Lutris's MIDI runners look for (Debian's fluid-soundfont puts it there)
if [ -f x86_64/usr/share/soundfonts/FluidR3_GS.sf2 ]; then
    install -Dm644 x86_64/usr/share/soundfonts/FluidR3_GS.sf2 -t /app/share/sounds/sf2/
fi
# Lutris looks for 7z first, and warns when it is missing; Fedora's 7zip package (7z) needs /usr/libexec/7zip, so 7za stands in
ln -sf 7za /app/bin/7z
# The GameMode daemon runs on the host; only the client side belongs here
rm -f /app/bin/gamemoded /app/bin/gamemode-simulate-game

for dir in gamescope X11 libdecor; do
    if [ -d "x86_64/usr/share/$dir" ]; then cp -a "x86_64/usr/share/$dir" /app/share/; fi
done
cp -a i686/usr/share/vulkan/implicit_layer.d/. /app/share/vulkan/implicit_layer.d/
cp -a x86_64/usr/share/vulkan/implicit_layer.d/. /app/share/vulkan/implicit_layer.d/

sed -i -e 's#/usr/\$LIB/#/app/links/$LIB/#g' -e 's#/usr/lib64/#/app/lib/#g' -e 's#"/usr/lib/#"/app/lib32/#g' \
    /app/share/vulkan/implicit_layer.d/*.json
# mangohud preloads "/usr/\$LIB/..." (the backslash keeps $LIB for the loader)
sed -i 's#/usr/\\\$LIB/#/app/links/\\$LIB/#g' /app/bin/mangohud
grep -q '/app/links/\\\$LIB/mangohud' /app/bin/mangohud
if grep -l '"/usr/' /app/share/vulkan/implicit_layer.d/*.json; then
    echo "a Vulkan layer manifest still points into /usr" >&2
    exit 1
fi
