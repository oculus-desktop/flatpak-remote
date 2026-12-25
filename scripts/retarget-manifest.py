#!/usr/bin/env python3
"""Point an upstream Flatpak manifest at the Oculus runtime, applying per-app overlays.

usage: retarget-manifest.py <manifest.(yml|json)> <out.json> <os-version> [<app-id>]

Environment: SDK_VERSIONS = file of "<rpm name> <version>" lines for the SDK; with it, modules listed in
apps/fedora-modules.yml are replaced by the SDK's Fedora packages when those are the same major version and same or newer.

Exit status 3 means the app is skipped by an explicit overlay `skip`; the reason is printed to stderr.

Overlays live in apps/overlays/: `_default.yml` applies to every app, `<app-id>.yml` to one app. Keys:
  skip: "reason"                 don't build this app (every skip needs the maintainer's approval; nothing is skipped automatically)
  set: {key: value}              deep-merge into the top-level manifest (build-options, finish-args are extended)
  remove-keys: [key, ...]        delete top-level keys; "add-extensions/<name>" deletes one entry of a mapping
  remove-items: {key: [item, ...]}   drop exact entries from top-level lists (finish-args, cleanup-commands, ...): how an
                                 overlay tightens permissions it cannot override; `set` only ever adds
  strict: true                   fail when a module or key the overlay names is not in the upstream manifest
  extra-data:                    have the user's machine download a module's source instead of shipping it: adds an
    <module name>:               extra-data source with the url and sha256 of the module's first url source
      filename: name             the name apply_extra finds it under
      drop-source: true          also remove the build-time source (nothing of it is needed in the image)
      all: true                  instead of the first url source: move every url source of the module to extra data,
                                 named by its dest-filename (or the url's file name), and drop it from the build
      keep: [name, ...]          with `all`: sources of these names stay build-time sources and are not extra data
  modules:
    <module name>:               edit a module (searched recursively)
      remove: true
      set: {key: value}          deep-merge into the module (lists are extended)
      replace-sources: [{match: "lxml-", with: {source}}]   swap the sources whose url/path contains `match`
      replace: {key: value}      overwrite keys of the module outright (e.g. `sources`, `buildsystem`, `build-commands`)
      patches: [file, ...]       patch files from apps/overlays/<app-id>/, applied to the module's source
      config-opts: [..]          appended to the module's config-opts
      remove-config-opts: [..]   exact config-opts entries to drop from the module
  keep-bundled: [module, ...]    modules to keep as bundled even though a Fedora package could replace them (e.g. the
                                 app's other bundled code needs the old API)
  add-modules: [{...}, ...]      modules inserted before the app's own modules; their relative `file`/`dir`/`patch`
                                 source paths are files in apps/overlays/<app-id>/, or else in apps/overlays/_shared/
  append-modules: [{...}, ...]   the same, after the app's own modules: changing one then leaves the earlier ones cached
"""
import copy
import json
import os
import pathlib
import re
import subprocess
import sys

import yaml

PLATFORM = "com.oculusdesktop.Platform"
SDK = "com.oculusdesktop.Sdk"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OVERLAYS = ROOT / "apps" / "overlays"
SHARED = OVERLAYS / "_shared"  # files several overlays use (the host-exec helper)
SKIP = 3
# freedesktop SDK extensions the Oculus remote has Fedora's build of (runtime/mirrored-extensions.txt). Both mount at
# the same /usr/lib/sdk/<name>, so a manifest's append-path keeps working
SDK_EXTENSIONS = {f"org.freedesktop.Sdk.Extension.{name}": f"org.fedoraproject.Sdk.Extension.{name}"
                  for name in (ROOT / "runtime" / "sdk-extensions.txt").read_text().split("\n")
                  if name and not name.startswith("#")}


def version_tuple(text):
    m = re.search(r"\d+(?:\.\d+)+", text or "")
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def pinned_version(module):
    """Version a module pins, from its git tag or source file name; None when it tracks a branch/commit."""
    for src in module.get("sources", []):
        if not isinstance(src, dict):
            continue
        if src.get("tag"):
            v = version_tuple(src["tag"])
        elif src.get("url") or src.get("path"):
            v = version_tuple((src.get("url") or src["path"]).rsplit("/", 1)[-1])
        else:
            continue
        if v:
            return v
    return None


def read_versions(path):
    versions = {}
    for line in pathlib.Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) == 2:
            versions[parts[0]] = version_tuple(parts[1]) or ()
    return versions


def fedora_replacements(modules, mapping, versions, app_id=None):
    """Return {module name: note} for bundled modules the SDK's Fedora packages can replace."""
    found = {}
    for m in walk_modules(modules):
        options = mapping.get(m.get("name"))
        pinned = pinned_version(m)
        if not options:
            continue
        for option in options:
            pkgs = option["packages"]
            if not all(p in versions for p in pkgs):
                continue
            have = versions[pkgs[0]]
            # `any-version`: a source with no parseable version (a bare git commit) is replaced anyway, for libraries
            # whose upstream is dead and whose last release is what Fedora ships
            if not pinned:
                if option.get("any-version") and have:
                    found[m["name"]] = f"{pkgs[0]} {'.'.join(map(str, have))} (unversioned source, any-version)"
                    break
                continue
            # `major-bump-apps` lists apps allowed to take a newer major version (e.g. a CLI-only use)
            bump = app_id in option.get("major-bump-apps", [])
            # `same-minor` accepts Fedora's package when major.minor match, even if its patch level is older
            loose = bool(option.get("same-minor")) and have[:2] == pinned[:2]
            if have and (((have[0] == pinned[0] or bump) and have >= pinned) or loose):
                found[m["name"]] = f"{pkgs[0]} {'.'.join(map(str, have))} >= pinned {'.'.join(map(str, pinned))}"
                break
    return found


def drop_modules(modules, names):
    out = []
    for m in modules:
        if isinstance(m, dict) and m.get("name") in names:
            continue
        if isinstance(m, dict) and "modules" in m:
            m = {**m, "modules": drop_modules(m["modules"], names)}
        out.append(m)
    return out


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
            # `replace` overwrites keys outright (lists included), e.g. to swap a module's pinned source for a newer release
            m.update(copy.deepcopy(edit.get("replace", {})))
            if edit.get("remove-config-opts") and "config-opts" in m:
                m["config-opts"] = [o for o in m["config-opts"] if o not in edit["remove-config-opts"]]
            if edit.get("config-opts"):
                m["config-opts"] = list(m.get("config-opts", [])) + list(edit["config-opts"])
            # `replace-sources`: swap individual sources whose url/path contains `match`, whatever version is pinned
            for rule in edit.get("replace-sources", []):
                m["sources"] = [copy.deepcopy(rule["with"]) if rule["match"] in str(src.get("url") or src.get("path") or "")
                                else src for src in m.get("sources", [])]
            for patch in edit.get("patches", []):
                m.setdefault("sources", []).append({"type": "patch", "path": str((patch_dir / patch).resolve())})
        out.append(m)
    return out


def apply_overlay(manifest, overlay, patch_dir):
    manifest = dict(manifest)
    # Before `set`, so that an entry removed and added again in one overlay ends up added
    for key, items in (overlay.get("remove-items") or {}).items():
        if isinstance(manifest.get(key), list):
            manifest[key] = [x for x in manifest[key] if x not in items]
    if "set" in overlay:
        manifest = deep_merge(manifest, overlay["set"])
    for key in overlay.get("remove-keys", []):
        parent, slash, child = key.partition("/")
        if not slash:
            manifest.pop(key, None)
        elif isinstance(manifest.get(parent), dict):
            manifest[parent] = {k: v for k, v in manifest[parent].items() if k != child}
    if overlay.get("modules"):
        manifest["modules"] = edit_modules(manifest.get("modules", []), overlay["modules"], patch_dir)
    if overlay.get("add-modules"):
        added = copy.deepcopy(overlay["add-modules"])
        for m in added:
            # Relative file/dir/patch sources of an added module are files kept next to the overlay (apps/overlays/<app-id>/)
            absolutize_sources(m, patch_dir.resolve())
        manifest["modules"] = added + list(manifest.get("modules", []))
    if overlay.get("append-modules"):
        appended = copy.deepcopy(overlay["append-modules"])
        for m in appended:
            absolutize_sources(m, patch_dir.resolve())
        manifest["modules"] = list(manifest.get("modules", [])) + appended
    return manifest


def check_strict(manifest, overlay):
    """Raise when the overlay names something the upstream manifest no longer has (its edit would silently do nothing)."""
    names = {m.get("name") for m in walk_modules(manifest.get("modules", []))}
    missing = [f"module {n}" for n in [*overlay.get("modules", {}), *overlay.get("extra-data", {})] if n not in names]
    for key in overlay.get("remove-keys", []):
        parent, slash, child = key.partition("/")
        if slash and child not in (manifest.get(parent) or {}):
            missing.append(key)
    for key, items in (overlay.get("remove-items") or {}).items():
        missing += [f"{key} entry {item}" for item in items if item not in (manifest.get(key) or [])]
    if missing:
        raise SystemExit("the overlay names things upstream no longer has: " + ", ".join(missing))


def download_size(url):
    """Size of the file behind url, from the server's headers."""
    out = subprocess.run(["curl", "-fsSLI", "--retry", "3", url], check=True, capture_output=True, text=True).stdout
    sizes = re.findall(r"(?im)^content-length:\s*(\d+)", out)
    if not sizes or int(sizes[-1]) == 0:
        raise SystemExit(f"no size for {url}")
    return int(sizes[-1])


def source_name(src):
    return src.get("dest-filename") or src["url"].rstrip("/").rsplit("/", 1)[-1]


def extra_data(src, filename, size_of):
    return {"type": "extra-data", "filename": filename, "url": src["url"], "sha256": src["sha256"],
            "size": size_of(src["url"])}


def all_extra_data(module, rule, size_of):
    keep = set(rule.get("keep", []))
    sources, names = [], []
    for src in module.get("sources", []):
        if not (isinstance(src, dict) and src.get("url")):
            sources.append(src)
            continue
        name = source_name(src)
        names.append(name)
        if name in keep:
            sources.append(src)
            continue
        if not src.get("sha256"):
            raise SystemExit(f"module {module['name']}: source {name} has no sha256, it cannot be extra data")
        sources.append(extra_data(src, name, size_of))
    if missing := keep - set(names):
        raise SystemExit(f"module {module['name']} no longer has the sources to keep: {', '.join(sorted(missing))}")
    if duplicate := sorted({n for n in names if names.count(n) > 1}):
        raise SystemExit(f"module {module['name']} has several sources named {', '.join(duplicate)}")
    if not any(s.get("type") == "extra-data" for s in sources if isinstance(s, dict)):
        raise SystemExit(f"module {module['name']} has no url source to turn into extra data")
    module["sources"] = sources


def add_extra_data(modules, wanted, size_of):
    for m in walk_modules(modules):
        rule = wanted.get(m.get("name"))
        if not rule:
            continue
        if rule.get("all"):
            all_extra_data(m, rule, size_of)
            continue
        sources = m.get("sources", [])
        src = next((s for s in sources if isinstance(s, dict) and s.get("url") and s.get("sha256")), None)
        if src is None:
            raise SystemExit(f"module {m['name']} has no url source to turn into extra data")
        extra = extra_data(src, rule["filename"], size_of)
        if rule.get("drop-source"):
            sources = [s for s in sources if s is not src]
        m["sources"] = [*sources, extra]


def substitute(value, variables):
    """Replace @NAME@ placeholders in an overlay's strings."""
    if isinstance(value, str):
        for name, replacement in variables.items():
            value = value.replace(f"@{name}@", replacement)
        return value
    if isinstance(value, list):
        return [substitute(v, variables) for v in value]
    if isinstance(value, dict):
        return {substitute(k, variables): substitute(v, variables) for k, v in value.items()}
    return value


def fedora_release():
    return re.search(r"(?m)^FEDORA_RELEASE=(\S+)", (ROOT / "config.env").read_text()).group(1)


def load_overlay(path):
    return yaml.safe_load(path.read_text()) or {} if path.exists() else {}


def retarget(manifest, version):
    manifest = dict(manifest)
    manifest["runtime"] = PLATFORM
    manifest["sdk"] = SDK
    manifest["runtime-version"] = version
    manifest.pop("base", None)
    manifest.pop("base-version", None)
    # Our SDK ships its other toolchains, so the freedesktop SDK extensions without a Fedora one here are dropped
    # A manifest written for Oculus names Fedora's extensions itself: keep those
    wanted = [SDK_EXTENSIONS.get(e, e) for e in manifest.pop("sdk-extensions", None) or []
              if e in SDK_EXTENSIONS or e in SDK_EXTENSIONS.values()]
    if wanted:
        manifest["sdk-extensions"] = wanted
    return manifest


def build(manifest, version, app_id=None, overlays_dir=OVERLAYS, versions=None, size_of=download_size):
    """Return (retargeted manifest, skip reason or None)."""
    default = load_overlay(overlays_dir / "_default.yml")
    app = load_overlay(overlays_dir / f"{app_id}.yml") if app_id else {}
    if app.get("skip"):
        return None, app["skip"]
    app = substitute(app, {"OS_VERSION": version, "FEDORA_RELEASE": fedora_release()})
    if app.get("strict"):
        check_strict(manifest, app)
    out = retarget(manifest, version)
    if versions is not None:
        mapping = load_overlay(ROOT / "apps" / "fedora-modules.yml")
        replaced = fedora_replacements(out.get("modules", []), mapping, versions, app_id)
        # `keep-bundled: [module, ...]` in an app's overlay opts those modules out of the Fedora replacement
        for name in app.get("keep-bundled", []):
            if replaced.pop(name, None):
                print(f"keeping the bundled module {name} (overlay keep-bundled)", file=sys.stderr)
        for name, note in replaced.items():
            print(f"using Fedora's {note} instead of bundled module {name}", file=sys.stderr)
        out["modules"] = drop_modules(out.get("modules", []), set(replaced))
    out = apply_overlay(out, default, overlays_dir)
    out = apply_overlay(out, app, overlays_dir / (app_id or ""))
    if app.get("extra-data"):
        out = copy.deepcopy(out)
        add_extra_data(out.get("modules", []), app["extra-data"], size_of)
    return out, None


def rpm_bundle_module(app_id, bundle_dir):
    """A module that unpacks the app's fetched RPMs (scripts/resolve-rpm-bundle.py) with apps/rpm-bundles/<id>.sh."""
    bundle_dir = pathlib.Path(bundle_dir).resolve()
    rows = json.loads((bundle_dir / "lock.json").read_text())
    script = ROOT / "apps" / "rpm-bundles" / f"{app_id}.sh"
    sources = [{"type": "file", "path": str(bundle_dir / r["file"])} for r in rows]
    sources.append({"type": "file", "path": str(script), "dest-filename": "unpack.sh"})
    return {"name": "oculus-rpm-bundle", "buildsystem": "simple", "build-commands": ["bash unpack.sh"],
            "sources": sources}


def load_manifest_text(text):
    try:
        return json.loads(text)  # strict JSON first: YAML rejects the tabs some JSON manifests use
    except ValueError:
        return yaml.safe_load(text)


PATH_SOURCES = {"file", "dir", "patch", "script", "archive", "shell"}


def absolutize_sources(module, base):
    """Make a module's relative source paths absolute, so the module can move out of its directory."""
    # a source given as a file name is a list of sources kept in that file (e.g. vendored crates)
    if module.get("sources"):
        module["sources"] = [str((base / s).resolve()) if isinstance(s, str) and (base / s).is_file() else s
                             for s in module["sources"]]
    for src in module.get("sources", []):
        if isinstance(src, dict) and src.get("type", "") in PATH_SOURCES and src.get("path") \
                and not os.path.isabs(src["path"]):
            path = base / src["path"]
            if not path.exists() and (SHARED / src["path"]).exists():
                path = SHARED / src["path"]
            src["path"] = str(path.resolve())
        # a patch source can list several files (`paths`), e.g. shared-modules/libayatana-appindicator
        if isinstance(src, dict) and src.get("type") == "patch" and isinstance(src.get("paths"), list):
            src["paths"] = [p if os.path.isabs(p) else str((base / p).resolve()) for p in src["paths"]]
    for sub in module.get("modules", []):
        if isinstance(sub, dict):
            absolutize_sources(sub, base)


def inline_includes(modules, base):
    """Replace modules given as file names (`- tesseract.yml`) with their contents, so overlays can edit them."""
    out = []
    for m in modules:
        if isinstance(m, str):
            path = (base / m).resolve()
            loaded = load_manifest_text(path.read_text())
            for item in loaded if isinstance(loaded, list) else [loaded]:
                if isinstance(item, dict):
                    item = copy.deepcopy(item)
                    if "modules" in item:
                        item["modules"] = inline_includes(item["modules"], path.parent)
                    absolutize_sources(item, path.parent)
                out.append(item)
        else:
            if isinstance(m, dict) and "modules" in m:
                m = {**m, "modules": inline_includes(m["modules"], base)}
            out.append(m)
    return out


def main(argv):
    if len(argv) not in (4, 5):
        print(__doc__, file=sys.stderr)
        return 2
    src, dst, version = argv[1:4]
    app_id = argv[4] if len(argv) == 5 else None
    with open(src) as f:
        text = f.read()
        manifest = load_manifest_text(text)
    if isinstance(manifest.get("modules"), list):
        manifest["modules"] = inline_includes(manifest["modules"], pathlib.Path(src).resolve().parent)
    if app_id and (ROOT / "apps" / "contracts" / f"{app_id}.yml").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "check-contract.py"), app_id, src], check=True)
    versions = read_versions(os.environ["SDK_VERSIONS"]) if os.environ.get("SDK_VERSIONS") else None
    out, reason = build(manifest, version, app_id, versions=versions)
    if reason:
        print(f"skip: {reason}", file=sys.stderr)
        return SKIP
    if os.environ.get("RPM_BUNDLE_DIR"):
        out["modules"] = [rpm_bundle_module(app_id, os.environ["RPM_BUNDLE_DIR"]), *out.get("modules", [])]
    with open(dst, "w") as f:
        json.dump(out, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
