#!/usr/bin/env python3
"""Work out which apps need rebuilding.

Writes a JSON object to stdout:
  {"runtime": bool, "apps": [{id, repo, manifest, tag, sha, default}, ...]}
An app is rebuilt when its upstream tag/commit changed since state/versions.json, or when the runtime
is rebuilt (apps are built against it). The runtime is rebuilt when its inputs change: config.env,
runtime/*, the Pantheon repo image digest (PANTHEON_DIGEST), or the digests of Fedora's runtime and SDK
images (FEDORA_BASE_DIGESTS).
"""
import hashlib
import json
import os
import pathlib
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
    sha = gh(f"repos/{repo}/commits/{app['ref']}")["sha"]
    return app["ref"], sha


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
    return h.hexdigest()


def decide(apps, state, resolver, fingerprint, force=False):
    runtime_changed = force or state.get("runtime") != fingerprint
    todo = []
    for app in apps:
        try:
            tag, sha = resolver(app)
        except subprocess.CalledProcessError as e:
            # One app's upstream being unreachable must not stop the others from building
            print(f"warning: can't resolve {app['id']}: {e}", file=sys.stderr)
            continue
        if runtime_changed or force or state.get("apps", {}).get(app["id"]) != sha:
            todo.append({**app, "tag": tag, "sha": sha})
    return {"runtime": runtime_changed, "fingerprint": fingerprint, "apps": todo}


def main():
    apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
    state_file = ROOT / "state" / "versions.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    force = os.environ.get("FORCE_REBUILD") == "true"
    json.dump(decide(apps, state, resolve, runtime_fingerprint(), force), sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
