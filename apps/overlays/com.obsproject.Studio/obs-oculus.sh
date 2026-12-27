#!/bin/sh
# Starts OBS through zypak, which gives the browser source's Chromium its sandbox inside Flatpak (cef/README.md)
export ZYPAK_CEF_LIBRARY_PATH=/app/extensions/cef/lib64/libcef.so
export ZYPAK_ZYGOTE_STRATEGY_SPAWN=0
exec zypak-wrapper /app/bin/obs-bin "$@"
