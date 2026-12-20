#!/usr/bin/env python3
"""Mark a built app as getting round parental controls, or as one that works on Oculus, when its overlay says so.

usage: mark-oci.py <app-id> <image.oci>

apps/overlays/<app-id>.yml may carry `bypasses-parental-controls: true`. Oculus Software and the family service warn on
the AppStream value that puts in the image's `org.freedesktop.appstream.appdata` label, which is what the remote's index
serves. It is set on the finished image because AppStream compose, run by flatpak-builder, drops <custom> values from
the metainfo. apps/overlays/<app-id>.yml may also carry `works-on-oculus: true` for apps that don't use the system toolkit (Electron and
Chromium apps, for example): that adds `com.oculusdesktop.works-on-oculus`, which makes Software show "Works on Oculus"
instead of "Made for Oculus". Does nothing for other apps. Exit status 1 when the image has no AppStream data to mark.
"""
import importlib.util
import json
import pathlib
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
LABEL = "org.freedesktop.appstream.appdata"
WORKS_KEY = "com.oculusdesktop.works-on-oculus"


def retarget_app():
    """scripts/retarget-app.py, which marks Fedora's browsers the same way."""
    spec = importlib.util.spec_from_file_location("retarget_app", HERE / "retarget-app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def mark(image, bypasses=True, works=False, values=None):
    ra = retarget_app()
    bl = ra.bl
    image = pathlib.Path(image)
    index = bl.read_json(image / "index.json")
    entry = index["manifests"][0]
    manifest = bl.read_json(bl.blob_path(image, entry["digest"]))
    config = bl.read_json(bl.blob_path(image, manifest["config"]["digest"]))
    labels = config.get("config", {}).get("Labels", {})
    if LABEL not in labels:
        raise SystemExit(f"{image}: no AppStream data to mark")
    extra = dict(values or {})
    if works:
        extra[WORKS_KEY] = "true"
    labels[LABEL] = ra.mark_appdata(labels[LABEL], extra=extra, marker=bypasses)
    manifest["config"]["digest"], manifest["config"]["size"] = bl.add_blob(image, json.dumps(config).encode())
    entry["digest"], entry["size"] = bl.add_blob(image, json.dumps(manifest).encode())
    (image / "index.json").write_text(json.dumps(index))


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    overlay = HERE.parent / "apps" / "overlays" / f"{argv[1]}.yml"
    config = (yaml.safe_load(overlay.read_text()) or {}) if overlay.exists() else {}
    bypasses = bool(config.get("bypasses-parental-controls"))
    works = bool(config.get("works-on-oculus"))
    if bypasses or works:
        mark(argv[2], bypasses, works)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
