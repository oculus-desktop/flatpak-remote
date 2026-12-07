#!/usr/bin/env python3
"""Make an app's launcher hand over files, not URIs: `Exec=… %U` becomes `%F` (and `%u` becomes `%f`), and
`DBusActivatable=true` is dropped.

Usage: file-exec.py <source dir> <app id> <retargeted manifest .json>

A launcher with only `%U`/`%u` makes GIO pass the raw URI of a file, so a file on an online account (onedrive://,
google-drive://), which only the host's GVfs can read, reaches the sandboxed app as a URI it cannot open. With `%F`
GIO passes the host path instead, Flatpak exports it through the document portal and the app gets a readable file.

Most elementary apps keep their launcher in their own source tree and are rewritten there. Apps built from a
release tarball (Papers, Font Viewer, File Roller) have none, so a last build module edits the installed launcher.

Only the main `[Desktop Entry]` Exec is changed, never a `[Desktop Action]`. Fails when nothing matched, so an
upstream change cannot silently drop the fix (same convention as edit-metainfo.py).
"""
import json
import pathlib
import re
import sys

SWAP = {"%U": "%F", "%u": "%f"}


def rewrite(path):
    out, in_entry, changed = [], False, False
    for line in path.read_text().splitlines(keepends=True):
        if line.startswith("["):
            in_entry = line.strip() == "[Desktop Entry]"
        elif in_entry and line.strip() == "DBusActivatable=true":
            changed = True
            continue  # GIO would send raw URIs over D-Bus and skip Exec
        elif in_entry and line.startswith("Exec="):
            new = re.sub(r"%[Uu]\b", lambda m: SWAP[m.group(0)], line)
            changed |= new != line
            line = new
        out.append(line)
    if changed:
        path.write_text("".join(out))
    return changed


def main():
    src, app_id = pathlib.Path(sys.argv[1]), sys.argv[2]
    files = [p for p in src.rglob("*.desktop*") if p.is_file() and ".git" not in p.parts and "po" not in p.parts]
    changed = [p for p in files if rewrite(p)]
    if not changed and len(sys.argv) > 3:
        manifest = pathlib.Path(sys.argv[3])
        data = json.loads(manifest.read_text())
        awk = r'/^\[/{e=($0=="[Desktop Entry]")} e&&/^DBusActivatable=true$/{next} e&&/^Exec=/{sub(/ %U$/," %F");sub(/ %u$/," %f")} {print}'
        launcher = f"/app/share/applications/{app_id}.desktop"
        data["modules"].append({
            "name": "file-exec",
            "buildsystem": "simple",
            "build-commands": [
                f"awk '{awk}' {launcher} > launcher.tmp",
                f"grep -qE '^Exec=.* %[Ff]$' launcher.tmp",
                f"install -m644 launcher.tmp {launcher}",
            ],
        })
        manifest.write_text(json.dumps(data, indent=4))
        print(f"file-exec: {manifest.name}: file-exec module")
        return
    if not changed:
        sys.exit(f"file-exec: no %U/%u Exec line found for {app_id} (upstream changed? update scripts/file-exec.py)")
    for p in changed:
        print(f"file-exec: {p.relative_to(src)}")


if __name__ == "__main__":
    main()
