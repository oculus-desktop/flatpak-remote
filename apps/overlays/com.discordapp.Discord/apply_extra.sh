#!/bin/sh
# Runs on the user's machine in /app/extra, after Flatpak has downloaded and verified Discord's files. It does what
# Flathub's build-commands and post-install do at build time (see apps/overlays/com.discordapp.Discord.yml).
set -eu

mkdir -p discord/modules
/app/bin/brotli -cd discord.tar.br | tar --no-same-owner -xf - -C discord --strip-components 1
rm discord.tar.br
for module in *_module.tar.br; do
  target=discord/modules/${module%_module.tar.br}
  mkdir -p "$target"
  /app/bin/brotli -cd -- "$module" | tar --no-same-owner -xf - -C "$target" --strip-components 1
  rm "$module"
done

# Krisp (noise suppression) fails to start without this directory
mkdir -p discord/modules/discord_krisp/KMS/logs

# Keep Discord's own updater off and point it at the modules unpacked here
python3 - <<'PY'
import json, pathlib
path = pathlib.Path("discord/resources/build_info.json")
info = json.loads(path.read_text())
info.update(newUpdater=False, localModulesRoot="/app/discord/modules")
path.write_text(json.dumps(info, indent=2))
PY

# MediaPipe (video backgrounds) opens its models read-write; /app is read-only, so discord.sh copies them to /var/data
mkdir -p discord/mediapipe_models
for model in discord/modules/discord_voice/*.tflite; do
  [ -e "$model" ] || continue
  name=${model##*/}
  mv "$model" "discord/mediapipe_models/$name"
  ln -s "/var/data/mediapipe_models/$name" "$model"
done

# The window must carry the menu entry's name, or the Dock cannot match the two
python3 /app/libexec/oculus-set-desktop-name.py discord/resources/app.asar com.discordapp.Discord.desktop
