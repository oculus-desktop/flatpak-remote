#!/bin/bash
# `flatpak build-export` checks an app's icon in a sandbox of its own, which can't be created inside this app's
# sandbox. Run the same check without that second sandbox.
args=()
for arg in "$@"; do
    [ "$arg" = --sandbox ] || args+=("$arg")
done
exec "${FLATPAK_VALIDATE_ICON_BIN:-/app/libexec/flatpak-validate-icon}" "${args[@]}"
