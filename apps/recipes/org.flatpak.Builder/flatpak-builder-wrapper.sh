#!/bin/bash
# The build itself runs the host's flatpak, which can create the sandboxes this app can't (as Flathub's does)
FLATPAK_BINARY=$(flatpak-spawn --host which flatpak 2>/dev/null)
export FLATPAK_BINARY
export FLATPAK_USER_DIR=$HOME/.local/share/flatpak
export FLATPAK_VALIDATE_ICON=${FLATPAK_VALIDATE_ICON:-/app/bin/flatpak-validate-icon-nested}
# rofiles-fuse needs FUSE, which a sandboxed app has no access to
exec flatpak-builder --disable-rofiles-fuse "$@"
