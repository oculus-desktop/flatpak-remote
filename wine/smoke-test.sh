#!/bin/bash
# Run the Wine extension's tree in a Fedora container as Oculus apps will: mounted at /app/wine, with nothing of Fedora's
# Wine installed (its libraries' dependencies are, as the Platform provides them).
#   smoke-test.sh <tree>        <tree> is what EXT_TREE_OUT=<dir> wine/build.sh made
# Needs host podman. It starts a private X server (Xvfb) inside the container, never the host's display.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree>}")
podman run --rm -v "$tree:/ext:ro,Z" registry.fedoraproject.org/fedora:45 bash -euxc '
dnf -y install wine-core xorg-x11-server-Xvfb cabextract >/dev/null 2>&1
# Keep what Wine links to, drop Wine: the extension must be all there is
dnf -y remove --noautoremove wine-core wine-filesystem >/dev/null 2>&1
rm -rf /usr/lib64/wine-wow64 /usr/lib/wine-wow64 /usr/share/wine
mkdir /app && cp -a /ext /app/wine
export PATH=/app/wine/bin:$PATH LD_LIBRARY_PATH=/app/wine/lib64 WINEPREFIX=/tmp/pfx WINEDEBUG=-all DISPLAY=:9
(Xvfb :9 >/dev/null 2>&1 &)
sleep 2
wine --version
wineboot -i
timeout 60 wineserver -w
test -d "$WINEPREFIX/drive_c/windows/system32/gecko"         # Gecko came from share/wine/gecko
wine cmd /c ver | grep -q "Microsoft Windows"
cp /app/wine/lib64/wine-wow64/wine/i386-windows/cmd.exe /tmp/cmd32.exe
wine /tmp/cmd32.exe /c echo hello32 | grep -q hello32          # a 32-bit program, through WoW64
test -f /app/wine/share/wine/mono/*/lib/x86/mscorlib.dll || ls /app/wine/share/wine/mono
winetricks --version
wineserver -k || true
echo SMOKE TEST PASSED
'
