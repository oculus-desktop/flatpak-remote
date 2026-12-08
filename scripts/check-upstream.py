#!/usr/bin/env python3
"""Work out which apps need rebuilding.

Writes a JSON object to stdout:
  {"runtime": bool, "apps": [{id, repo, manifest, tag, sha, default}, ...]}
An apps.yml entry may set `path`: the app lives in that directory of a multi-app repo, and only commits touching it count.
An app is rebuilt when its upstream tag/commit changed since state/versions.json, or when the runtime
is rebuilt (apps are built against it). The runtime is rebuilt when its inputs change: config.env,
runtime/*, the Pantheon repo image digest (PANTHEON_DIGEST), or the digests of Fedora's runtime and SDK
images (FEDORA_BASE_DIGESTS).
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


def gh(path):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def resolve(app):
    """Return (tag, sha) of the upstream source to build."""
    repo = app["repo"]
    if app["ref"] == "release":
        tag = gh(f"repos/{repo}/releases/latest")["tag_name"]
        sha = gh(f"repos/{repo}/commits/{tag}")["sha"]
        return tag, sha
    if app.get("path"):
        # A repo that holds many apps (a registry): the app only changes when its own directory does, so rebuild on the
        # last commit that touched `path`, not on every commit to the branch
        commits = gh(f"repos/{repo}/commits?sha={app['ref']}&path={app['path']}&per_page=1")
        if not commits:
            raise subprocess.CalledProcessError(1, f"gh api commits path={app['path']}", stderr="no commit touches the path")
        return app["ref"], commits[0]["sha"]
    sha = gh(f"repos/{repo}/commits/{app['ref']}")["sha"]
    return app["ref"], sha


def reviewed_apps(excluded):
    """Third-party apps elementary reviewed for its AppCenter: one JSON per app in appcenter-reviews
    ({source, commit, version}). The manifest is found in the source repo at build time (manifest: auto)."""
    apps = []
    for f in gh("repos/elementary/appcenter-reviews/contents/applications"):
        if not f["name"].endswith(".json"):
            continue
        app_id = f["name"][:-5]
        if app_id in excluded:
            continue
        try:
            info = json.loads(subprocess.run(["curl", "-fsSL", f["download_url"]], check=True,
                                             capture_output=True, text=True).stdout)
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
        m = re.match(r"https://github\.com/([^/]+/[^/]+?)(\.git)?/?$", info.get("source", ""))
        if not m:
            continue  # only GitHub sources are supported
        apps.append({"id": app_id, "repo": m.group(1), "manifest": "auto", "ref": info["commit"],
                     "pinned": info.get("version", info["commit"][:7]), "default": False})
    return apps


def runtime_fingerprint():
    h = hashlib.sha256()
    h.update((ROOT / "config.env").read_bytes())
    for p in sorted((ROOT / "runtime").rglob("*")):
        if p.is_file():
            h.update(p.relative_to(ROOT).as_posix().encode())
            h.update(p.read_bytes())
    # The runtime follows Fedora's base images and the Pantheon repo: a new digest of either means a rebuild
    h.update(os.environ.get("PANTHEON_DIGEST", "").encode())
    h.update(os.environ.get("FEDORA_BASE_DIGESTS", "").encode())
    # ...and the latest versions of the extra Fedora packages (and their dependencies) the runtimes install
    h.update(os.environ.get("FEDORA_RPMS_HASH", "").encode())
    return h.hexdigest()


PLAIN_KEYS = {"id", "repo", "manifest", "ref", "default", "notes", "path"}


def overlay_hash(app_id):
    """Hash of everything downstream that changes how an app is built: its overlays and patches, and its apps.yml
    build switches (native, file_exec, ... : not the plain id/repo/manifest/ref/notes fields, so those edits don't rebuild)."""
    h = hashlib.sha256()
    entry = next((a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"] if a["id"] == app_id), {})
    switches = {k: v for k, v in entry.items() if k not in PLAIN_KEYS}
    if switches:
        h.update(json.dumps(switches, sort_keys=True).encode())
        if switches.get("file_exec"):
            h.update((ROOT / "scripts" / "file-exec.py").read_bytes())
    paths = [ROOT / "apps" / "overlays" / "_default.yml", ROOT / "apps" / "overlays" / f"{app_id}.yml",
             ROOT / "apps" / "contracts" / f"{app_id}.yml"]
    paths += sorted((ROOT / "apps" / "rpm-bundles").glob(f"{app_id}.*"))
    for d in (ROOT / "apps" / "overlays" / app_id, ROOT / "apps" / "patches" / app_id):
        if d.is_dir():
            paths += sorted(q for q in d.rglob("*") if q.is_file())
    # Files shared between overlays (the host-exec helper) change the build of every app whose overlay uses them
    own = ROOT / "apps" / "overlays" / f"{app_id}.yml"
    own_text = own.read_text() if own.is_file() else ""
    for shared in sorted((ROOT / "apps" / "overlays" / "_shared").glob("*")):
        if shared.is_file() and shared.name in own_text:
            paths.append(shared)
    for q in paths:
        if q.is_file():
            h.update(q.relative_to(ROOT).as_posix().encode())
            h.update(q.read_bytes())
    return h.hexdigest()[:12]


def compat_fingerprint(lock_hash):
    """Everything the i386 extension is made of: which Fedora packages (their lock's hash) and how they are packed."""
    h = hashlib.sha256(lock_hash.encode())
    for p in [ROOT / "config.env", ROOT / "nvidia-gl" / "make-extension.py", ROOT / "runtime" / "build-layered.py",
              ROOT / "scripts" / "check-elf-deps.py", *sorted((ROOT / "compat-i386").glob("*"))]:
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def decide(apps, state, resolver, content, force=False, overlay=overlay_hash, bundles=None):
    """An app is rebuilt when its upstream commit or our overlays/patches changed, or the runtime *content* it is built
    against changed (a hash of Fedora's base layers plus our layer, so unrelated RPM rebuilds don't count).
    A build that failed is not retried until one of those changes (state["failed"][id] = {key, fp})."""
    runtime_changed = force or state.get("runtime_content") != content
    todo = []
    for app in apps:
        try:
            tag, sha = (app["pinned"], app["ref"]) if "pinned" in app else resolver(app)
        except subprocess.CalledProcessError as e:
            # One app's upstream being unreachable must not stop the others from building
            print(f"warning: can't resolve {app['id']}: {e}", file=sys.stderr)
            continue
        key = f"{sha}:{overlay(app['id'])}"
        if app.get("rpm_bundle"):
            # Fedora packages built into the app: a new version of one rebuilds it
            bundle = (bundles or {}).get(app["id"])
            if not bundle:
                print(f"warning: no package lock for {app['id']}, not building it", file=sys.stderr)
                continue
            key += f":{bundle}"
        failed = state.get("failed", {}).get(app["id"]) or {}
        known_failure = failed.get("key") == key and failed.get("fp") == content
        built = state.get("apps", {}).get(app["id"]) == key
        if force or runtime_changed or not (built or known_failure):
            todo.append({**app, "tag": tag, "sha": sha, "key": key})
    return {"runtime_content": content, "apps": todo}


def runtime_plan(state, fingerprint, force=False):
    """Stage 1: does the runtime need building? (its inputs changed: our files, the Pantheon repo, Fedora's base images)"""
    return {"runtime": force or state.get("runtime") != fingerprint, "fingerprint": fingerprint}


def with_source_ref(app):
    """An overlay's `source-ref: <branch>` builds the app from that branch's head instead of its pinned commit."""
    path = ROOT / "apps" / "overlays" / f"{app['id']}.yml"
    ref = (yaml.safe_load(path.read_text()) or {}).get("source-ref") if path.exists() else None
    if not ref:
        return app
    return {k: v for k, v in app.items() if k != "pinned"} | {"ref": ref}


def load_apps():
    apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
    cfg = yaml.safe_load((ROOT / "apps" / "excluded.yml").read_text())
    excluded = set(cfg.get("excluded", []))
    apps = [a for a in apps if a["id"] not in excluded]
    if cfg.get("include_reviewed", True):
        have = {a["id"] for a in apps}
        # An elementary app rebuilt under its Oculus ID (com.oculusdesktop.X) is also the reviewed app io.elementary.X: don't
        # build that one a second time from its old reviewed commit
        have |= {"io.elementary." + a["id"].split(".", 2)[2] for a in apps if a["id"].startswith("com.oculusdesktop.")}
        apps += [a for a in reviewed_apps(excluded) if a["id"] not in have]
    if len(apps) > 250:  # GitHub's matrix limit is 256
        print(f"warning: {len(apps)} apps, building the first 250", file=sys.stderr)
    return [with_source_ref(a) for a in apps[:250]]


def main(argv):
    """check-upstream.py runtime   -> {"runtime": bool, "fingerprint": ...}
    check-upstream.py apps      -> {"runtime_content": ..., "apps": [...]}   (RUNTIME_CONTENT = hash of the runtimes
                                    just built; unset when the runtime wasn't rebuilt, then the recorded one is used;
                                    RPM_BUNDLE_HASHES = {app id: lock hash} for apps with rpm_bundle)
    check-upstream.py compat <lock hash>  -> {"compat": bool, "fingerprint": ...}   (rebuild the i386 extension?)"""
    stage = argv[1] if len(argv) > 1 else ""
    state_file = ROOT / "state" / "versions.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    force = os.environ.get("FORCE_REBUILD") == "true"
    if stage == "runtime":
        out = runtime_plan(state, runtime_fingerprint(), force)
    elif stage == "apps":
        content = os.environ.get("RUNTIME_CONTENT") or state.get("runtime_content", "")
        bundles = json.loads(os.environ.get("RPM_BUNDLE_HASHES") or "{}")
        out = decide(load_apps(), state, resolve, content, force, bundles=bundles)
    elif stage == "compat" and len(argv) == 3:
        fingerprint = compat_fingerprint(argv[2])
        out = {"compat": force or state.get("compat_i386") != fingerprint, "fingerprint": fingerprint}
    else:
        print(main.__doc__, file=sys.stderr)
        return 2
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
