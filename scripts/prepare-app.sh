#!/bin/bash
# Fetch an app's source, apply downstream patches and retarget its manifest at the Oculus runtime.
#   prepare-app.sh <app-id> <GitHub owner/name, or an https clone URL> <manifest path or "auto"> <commit> <out-dir>
# Writes oculus-manifest.json next to the app's own manifest (so relative paths still work) and its path, relative to
# <out-dir>, to <out-dir>/.oculus-manifest-path.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

id=$1 repo=$2 manifest=$3 ref=$4 out=$5

# An approved skip is decided before the source is fetched (the source of a skipped app may no longer be reachable)
if grep -q '^skip:' "$here/../apps/overlays/$id.yml" 2>/dev/null; then
    echo "skip: $(sed -n 's/^skip: *//p' "$here/../apps/overlays/$id.yml" | head -1)" >&2
    exit 3
fi

case "$repo" in
    # A `git:` source can be any host: nothing but https, including for its submodules
    https://*) url=$repo; export GIT_ALLOW_PROTOCOL=https GIT_TERMINAL_PROMPT=0 ;;
    *) url="https://github.com/$repo.git" ;;
esac
git clone --quiet -- "$url" "$out"
git -C "$out" checkout --quiet "$ref"
git -C "$out" submodule update --init --recursive --quiet || true

# A recipe of ours that follows a program without releases (apps.yml `upstream`) points itself at one commit of it. The script
# is this repository's, never one that came with the source just fetched.
if [ -x "$here/../apps/recipes/$id/prepare.sh" ]; then
    "$here/../apps/recipes/$id/prepare.sh" "$out"
fi

# Downstream patches for an app live in apps/patches/<id>/*.patch
if compgen -G "$here/../apps/patches/$id/*.patch" >/dev/null; then
    for p in "$here/../apps/patches/$id/"*.patch; do
        git -C "$out" apply "$p"
    done
fi

# Upstream's AppStream text that is wrong for the Oculus build (apps/overlays/<id>.yml, `metainfo:`); fails when it no longer matches
python3 "$here/edit-metainfo.py" "$out" "$id"

# elementary's own apps (and ours that started as them, such as Code): AppStream developer, links and screenshots must not present
# them as elementary products. Apps marked `native: true` in apps.yml originate at Oculus (own ID, metadata and
# tracker), so there is nothing to rebrand or rename.
native=$(python3 -c '
import sys, yaml
apps = yaml.safe_load(open(sys.argv[1]))["apps"]
print(any(a["id"] == sys.argv[2] and a.get("native") for a in apps))
' "$here/../apps/apps.yml" "$id")
if [ "$native" != True ]; then
    case "$id" in
        com.oculusdesktop.*)
            python3 "$here/rebrand-metainfo.py" "$out"
            # The app is rebuilt under its Oculus Desktop ID: application id, desktop file, icons, resource paths and the
            # manifest file name all follow (GSettings schema ids are kept). scripts/rename-ids.py is a copy of
            # packages/scripts/rename-ids.py.
            python3 "$here/rename-ids.py" --no-git "$out" ;;
    esac
fi

if [ "$manifest" = auto ]; then
    # Candidates, shallowest first; take the one whose app-id is this app's (a repo can hold a release and a "Devel" manifest
    # under the same file name)
    manifest=$(cd "$out" && find . -maxdepth 3 \( -name "$id.json" -o -name "$id.yml" -o -name "$id.yaml" \) | sed 's|^\./||' |
        awk -F/ '{print NF, $0}' | sort -n -k1,1 -k2 | cut -d' ' -f2- |
        python3 -c '
import json, sys, yaml
want = sys.argv[1]
paths = [l.strip() for l in sys.stdin if l.strip()]
for path in paths:
    try:
        text = open(path).read()
        try:
            data = json.loads(text)
        except ValueError:
            data = yaml.safe_load(text)
    except Exception:
        continue
    if isinstance(data, dict) and (data.get("app-id") or data.get("id")) == want:
        print(path)
        sys.exit(0)
if paths:
    print(paths[0])
' "$id" | head -1)
    [ -n "$manifest" ] || { echo "no manifest for $id in $repo" >&2; exit 1; }
fi

# Next to the original manifest: its relative paths (sources, included modules) are relative to its own directory
dest="$(dirname "$manifest")/oculus-manifest.json"
rc=0
python3 "$here/retarget-manifest.py" "$out/$manifest" "$out/$dest" "$OS_VERSION" "$id" || rc=$?
[ "$rc" -eq 0 ] || exit "$rc"
echo "$dest" > "$out/.oculus-manifest-path"

# Apps flagged `file_exec: true` in apps.yml open files: their launcher must pass files (%F), not URIs (%U), so files on
# online accounts reach the sandbox through the document portal (scripts/file-exec.py).
file_exec=$(python3 -c '
import sys, yaml
apps = yaml.safe_load(open(sys.argv[1]))["apps"]
print(any(a["id"] == sys.argv[2] and a.get("file_exec") for a in apps))
' "$here/../apps/apps.yml" "$id")
if [ "$file_exec" = True ]; then
    python3 "$here/file-exec.py" "$out" "$id" "$out/$dest"
fi

