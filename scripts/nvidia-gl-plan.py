#!/usr/bin/env python3
"""Which NVIDIA GL extension versions need building?

usage: nvidia-gl-plan.py            (env: HOST_VERSIONS = driver versions the OS images ship, space separated;
                                      FORCE_REBUILD=true to rebuild everything)
Writes {"todo": [versions], "keep": [versions], "script": hash} as JSON.

The extension must match the host's driver version exactly, so every driver version the published OS image ships
needs an extension. Versions already published stay for a while (installed systems that haven't updated yet still run
the older driver); only the newest KEEP are kept. A change to nvidia-gl/ rebuilds the kept versions.
"""
import hashlib
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEEP = 3


def version_key(v):
    return [int(x) for x in re.findall(r"\d+", v)]


def script_hash():
    h = hashlib.sha256()
    h.update((ROOT / "config.env").read_bytes())
    for p in sorted((ROOT / "nvidia-gl").rglob("*")):
        if p.is_file():
            h.update(p.relative_to(ROOT).as_posix().encode())
            h.update(p.read_bytes())
    h.update((ROOT / "runtime" / "build-layered.py").read_bytes())  # make-extension.py reuses its helpers
    return h.hexdigest()[:16]


def plan(state, host_versions, current_script, force=False):
    published = list(state.get("versions", []))
    valid = re.compile(r"^\d+(\.\d+)+$")
    wanted = {v for v in host_versions if valid.match(v)}
    keep = sorted(set(published) | wanted, key=version_key)[-KEEP:]
    stale = force or state.get("script") != current_script
    todo = [v for v in keep if stale or v not in published]
    return {"todo": todo, "keep": keep, "script": current_script}


def main():
    state_file = ROOT / "state" / "nvidia-gl.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    host = os.environ.get("HOST_VERSIONS", "").split()
    json.dump(plan(state, host, script_hash(), os.environ.get("FORCE_REBUILD") == "true"), sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
