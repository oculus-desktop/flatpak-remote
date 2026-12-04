#!/usr/bin/env python3
"""Point an upstream Flatpak manifest at the Oculus runtime, applying per-app overlays.

usage: retarget-manifest.py <manifest.(yml|json)> <out.json> <os-version> [<app-id>]

Exit status 3 means the app is skipped (too old a runtime / explicit overlay `skip`); the reason is printed to stderr.

Overlays live in apps/overlays/: `_default.yml` applies to every app, `<app-id>.yml` to one app. Keys:
  skip: "reason"                 don't build this app
  allow-old-runtime: true        build even though the manifest targets io.elementary.Platform older than 6
  set: {key: value}              deep-merge into the top-level manifest (build-options, finish-args are extended)
  remove-keys: [key, ...]        delete top-level keys
  modules:
    <module name>:               edit a module (searched recursively)
      remove: true
      set: {key: value}          deep-merge into the module
      patches: [file, ...]       patch files from apps/overlays/<app-id>/, applied to the module's source
      config-opts: [..]          appended to the module's config-opts
  add-modules: [{...}, ...]      modules inserted before the app's own modules
"""
import copy
import json
import pathlib
import re
import sys

import yaml

PLATFORM = "com.oculusdesktop.Platform"
SDK = "com.oculusdesktop.Sdk"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OVERLAYS = ROOT / "apps" / "overlays"
SKIP = 3


def elementary_platform_version(manifest):
    """Major version of io.elementary.Platform the manifest targets, or None."""
    if manifest.get("runtime") != "io.elementary.Platform":
        return None
    m = re.match(r"(\d+)", str(manifest.get("runtime-version", "")))
    return int(m.group(1)) if m else None


MIN_ELEMENTARY_PLATFORM = 6  # granite 6 (GTK3) is the oldest toolkit the Oculus runtime ships


def is_too_old(manifest):
    """io.elementary.Platform 6 and 7 use granite 6 (GTK3) and 8+ granite 7 (GTK4): all shipped by the Oculus runtime.
    Older ones need granite 5 or earlier, which we don't ship."""
    v = elementary_platform_version(manifest)
    return v is not None and v < MIN_ELEMENTARY_PLATFORM


def deep_merge(base, extra):
    """Merge `extra` into `base`: dicts recurse, lists are extended (without duplicates), scalars replaced."""
    if isinstance(base, dict) and isinstance(extra, dict):
        out = dict(base)
        for k, v in extra.items():
            out[k] = deep_merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    if isinstance(base, list) and isinstance(extra, list):
        return base + [x for x in extra if x not in base]
    return copy.deepcopy(extra)


def walk_modules(modules):
    for m in modules:
        if isinstance(m, dict):
            yield m
            yield from walk_modules(m.get("modules", []))


def edit_modules(modules, edits, patch_dir):
    out = []
    for m in modules:
        if not isinstance(m, dict):
            out.append(m)
            continue
        edit = edits.get(m.get("name"))
        if edit and edit.get("remove"):
            continue
        m = dict(m)
        if "modules" in m:
            m["modules"] = edit_modules(m["modules"], edits, patch_dir)
        if edit:
            if "set" in edit:
                m = deep_merge(m, edit["set"])
            if edit.get("config-opts"):
                m["config-opts"] = list(m.get("config-opts", [])) + list(edit["config-opts"])
            for patch in edit.get("patches", []):
                m.setdefault("sources", []).append({"type": "patch", "path": str((patch_dir / patch).resolve())})
        out.append(m)
    return out


def apply_overlay(manifest, overlay, patch_dir):
    manifest = dict(manifest)
    if "set" in overlay:
        manifest = deep_merge(manifest, overlay["set"])
    for key in overlay.get("remove-keys", []):
        manifest.pop(key, None)
    if overlay.get("modules"):
        manifest["modules"] = edit_modules(manifest.get("modules", []), overlay["modules"], patch_dir)
    if overlay.get("add-modules"):
        manifest["modules"] = list(overlay["add-modules"]) + list(manifest.get("modules", []))
    return manifest


def load_overlay(path):
    return yaml.safe_load(path.read_text()) or {} if path.exists() else {}


def retarget(manifest, version):
    manifest = dict(manifest)
    manifest["runtime"] = PLATFORM
    manifest["sdk"] = SDK
    manifest["runtime-version"] = version
    manifest.pop("base", None)
    manifest.pop("base-version", None)
    # Our SDK ships its toolchains (rust included), so freedesktop SDK extensions are dropped
    manifest.pop("sdk-extensions", None)
    return manifest


def build(manifest, version, app_id=None, overlays_dir=OVERLAYS):
    """Return (retargeted manifest, skip reason or None)."""
    default = load_overlay(overlays_dir / "_default.yml")
    app = load_overlay(overlays_dir / f"{app_id}.yml") if app_id else {}
    if app.get("skip"):
        return None, app["skip"]
    if is_too_old(manifest) and not app.get("allow-old-runtime"):
        return None, f"targets io.elementary.Platform {manifest['runtime-version']}; Oculus ships granite 6 and newer"
    out = retarget(manifest, version)
    out = apply_overlay(out, default, overlays_dir)
    out = apply_overlay(out, app, overlays_dir / (app_id or ""))
    return out, None


def main(argv):
    if len(argv) not in (4, 5):
        print(__doc__, file=sys.stderr)
        return 2
    src, dst, version = argv[1:4]
    app_id = argv[4] if len(argv) == 5 else None
    with open(src) as f:
        manifest = yaml.safe_load(f)  # JSON is valid YAML
    out, reason = build(manifest, version, app_id)
    if reason:
        print(f"skip: {reason}", file=sys.stderr)
        return SKIP
    with open(dst, "w") as f:
        json.dump(out, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
