#!/bin/bash
# Build the apps with host services in a Fedora container that has the Oculus build of Flatpak, so that their manifests
# may use what only it has (--hidraw=vr, docs/adr/0046). The other lanes use Flathub's container and stock Flatpak.
# Usage, inside fedora:$FEDORA_RELEASE with the checkout at /work and the Pantheon repo at /repo:
#   build-service-lane.sh <apps-plan.json> <out dir>
set -euo pipefail

plan=${1:?usage: build-service-lane.sh <apps-plan.json> <out dir>}
out=${2:?}

# Everything, Flatpak included, comes with the Pantheon repo ahead of Fedora's, so the Oculus build is what gets installed
printf '[oculus-pantheon]\nname=Oculus Pantheon\nbaseurl=file:///repo\nenabled=1\ngpgcheck=0\npriority=10\n' \
    > /etc/yum.repos.d/oculus-pantheon.repo
dnf -y -q install flatpak flatpak-builder xorg-x11-server-Xvfb xorg-x11-xauth dbus-daemon python3 python3-pyyaml \
    binutils xz zstd bzip2 unzip patch git git-lfs rsync jq elfutils ostree skopeo which
# Stock Flatpak would build the manifest and silently drop what it doesn't know
rpm -q --qf '%{RELEASE}' flatpak | grep -q oculus || { echo "::error::flatpak isn't the Oculus build (is it in the Pantheon repo yet?)"; exit 1; }
flatpak build-finish --help | grep -q -- --hidraw || { echo "::error::this flatpak has no --hidraw"; exit 1; }

# The nested flatpak install of flatpak-builder needs a machine ID and a session bus
[ -s /etc/machine-id ] || tr -d - < /proc/sys/kernel/random/uuid > /etc/machine-id
DBUS_SESSION_BUS_ADDRESS=$(dbus-daemon --session --fork --print-address)
export DBUS_SESSION_BUS_ADDRESS

flatpak remote-add --if-not-exists oculus https://flatpakrepo.oculusdesktop.com/oculus.flatpakrepo
git config --global --add safe.directory '*'
python3 scripts/build-lane.py "$plan" services "$out"
